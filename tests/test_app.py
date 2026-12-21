"""MailPipe test suite — offline, pytest only."""
import json
import os
import sys

import pytest

TMP = os.path.join(os.path.dirname(__file__), "..", "test-tmp.db")
TMP = os.path.abspath(TMP)
os.environ["MAILPIPE_DB"] = TMP
if os.path.exists(TMP):
    os.remove(TMP)

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import app as mp  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def seed():
    with mp.app.app_context():
        mp.ensure_seed()
    yield
    if os.path.exists(TMP):
        os.remove(TMP)


@pytest.fixture()
def client():
    mp.app.config["TESTING"] = True
    with mp.app.test_client() as c:
        yield c


def login(c, email="admin@mailpipe.local"):
    return c.post("/login", data={"email": email, "password": "demo1234"},
                  follow_redirects=True)


def api_key():
    with mp.app.app_context():
        row = mp.q("SELECT key FROM api_keys WHERE user_id=1", one=True)
        return row["key"]


# ---------------------------------------------------------------- auth / pages
def test_login_ok_and_dashboard(client):
    r = login(client)
    assert r.status_code == 200
    assert b"Sales Pipeline" in r.data
    assert b"Fundraising" in r.data


def test_login_wrong_password(client):
    r = client.post("/login", data={"email": "admin@mailpipe.local",
                                    "password": "nope"}, follow_redirects=True)
    assert b"Wrong email" in r.data


def test_dashboard_requires_login(client):
    r = client.get("/dashboard")
    assert r.status_code == 302


def test_pwa_manifest_and_sw(client):
    login(client)
    r = client.get("/manifest.json")
    assert r.status_code == 200 and r.json["short_name"] == "MailPipe"
    assert client.get("/sw.js").status_code == 200
    assert client.get("/static/style.css").status_code == 200


# ---------------------------------------------------------------- pipelines
def test_pipeline_create_from_template(client):
    login(client)
    r = client.post("/pipelines/new", data={"name": "Hiring Test", "template": "hiring"},
                    follow_redirects=True)
    assert r.status_code == 200 and b"Hiring Test" in r.data
    with mp.app.app_context():
        stages = mp.q("SELECT name FROM stages WHERE pipeline_id="
                      "(SELECT id FROM pipelines WHERE name='Hiring Test')")
        assert [s["name"] for s in stages] == ["Applied", "Screen", "Interview",
                                               "Offer", "Hired", "Rejected"]


def test_ai_pipeline_creator_stub(client):
    login(client)
    r = client.post("/ai/pipeline_creator", data={"prompt": "onboard new clients fast"})
    assert r.status_code == 200
    assert r.json["mode"] == "local-stub"
    assert "stages" in r.json["result"]


def test_pipeline_view_and_filter(client):
    login(client)
    r = client.get("/pipelines/1")
    assert b"Acme Corp" in r.data and b"Kanban" in r.data
    r = client.get("/pipelines/1?min_value=20000")
    assert b"Acme Corp" not in r.data  # 12000 < 20000
    assert b"Globex pilot" in r.data


def test_add_stage_and_column(client):
    login(client)
    client.post("/pipelines/1/stage", data={"name": "On Hold"}, follow_redirects=True)
    client.post("/pipelines/1/column",
                data={"name": "Discount", "kind": "percent"}, follow_redirects=True)
    with mp.app.app_context():
        assert mp.q("SELECT 1 FROM stages WHERE pipeline_id=1 AND name='On Hold'",
                    one=True)
        assert mp.q("SELECT 1 FROM columns WHERE pipeline_id=1 AND name='Discount'",
                    one=True)


# ---------------------------------------------------------------- boxes
def test_box_create_fires_automation(client):
    login(client)
    before = client.get("/tasks").data.count(b"Send intro email")
    r = client.post("/boxes/new", data={"pipeline_id": 1, "name": "Automation Test Box"},
                    follow_redirects=True)
    assert r.status_code == 200 and b"Automation Test Box" in r.data
    after = client.get("/tasks").data.count(b"Send intro email")
    assert after == before + 1  # box_created automation created a follow-up task


def test_box_move_stage_and_magic(client):
    login(client)
    with mp.app.app_context():
        box = mp.q("SELECT * FROM boxes WHERE name='Acme Corp \u2014 Q1 deal'", one=True)
        stage = mp.q("SELECT id FROM stages WHERE pipeline_id=1 AND name='Proposal'",
                     one=True)
    r = client.post("/boxes/%d/move" % box["id"], data={"stage_id": stage["id"]},
                    follow_redirects=True)
    assert r.status_code == 200
    with mp.app.app_context():
        moved = mp.q("SELECT * FROM boxes WHERE id=?", (box["id"],), one=True)
        assert moved["stage_id"] == stage["id"]
        magic = mp.magic_columns(moved)
        assert magic["total_activity"] >= 2
        assert magic["days_in_stage"] == 0
        assert magic["freshness"] == "fresh"
        assert magic["creator"] == "admin@mailpipe.local"


def test_box_field_and_formula(client):
    login(client)
    with mp.app.app_context():
        col = mp.q("SELECT id FROM columns WHERE pipeline_id=1 AND name='Value'", one=True)
        box = mp.q("SELECT * FROM boxes WHERE name='Beta Labs renewal'", one=True)
    client.post("/boxes/%d/field" % box["id"],
                data={"column_id": col["id"], "value": "9000"}, follow_redirects=True)
    r = client.get("/boxes/%d" % box["id"])
    assert b"9000" in r.data
    # formula: Deal size = Value * 1 -> 9000
    assert b"9000" in r.data
    assert mp.eval_formula("Value * 0.1", {"Value": "9000"}) == 900.0
    assert mp.eval_formula("Value +", {"Value": "1"}).startswith("ERR")
    assert mp.eval_formula("__import__('os')", {"Value": "1"}).startswith("ERR")


def test_box_comment_mention_and_follow(client):
    login(client)
    with mp.app.app_context():
        box = mp.q("SELECT * FROM boxes WHERE name='Globex pilot'", one=True)
    client.post("/boxes/%d/comment" % box["id"],
                data={"body": "Hey @teammate@mailpipe.local please review"},
                follow_redirects=True)
    r = client.get("/boxes/%d" % box["id"])
    assert b"teammate@mailpipe.local" in r.data
    client.post("/boxes/%d/follow" % box["id"], follow_redirects=True)
    with mp.app.app_context():
        assert mp.q("SELECT 1 FROM box_followers WHERE box_id=?", (box["id"],), one=True)


def test_box_link_and_contact(client):
    login(client)
    with mp.app.app_context():
        b1 = mp.q("SELECT id FROM boxes WHERE name='Acme Corp \u2014 Q1 deal'", one=True)
        b2 = mp.q("SELECT id FROM boxes WHERE name='Beta Labs renewal'", one=True)
    client.post("/boxes/%d/link" % b1["id"], data={"linked_box_id": b2["id"]},
                follow_redirects=True)
    r = client.get("/boxes/%d" % b1["id"])
    assert b"Beta Labs renewal" in r.data


def test_call_log_and_meeting_with_ai_agenda(client):
    login(client)
    with mp.app.app_context():
        box = mp.q("SELECT id FROM boxes WHERE name='Hooli trial'", one=True)["id"]
    client.post("/boxes/%d/call" % box,
                data={"duration_min": 15, "notes": "Intro call", "outcome": "positive",
                      "followup": "1"}, follow_redirects=True)
    client.post("/boxes/%d/meeting" % box,
                data={"title": "Kickoff", "when_at": "2026-12-22 10:00",
                      "ai_agenda": "1"}, follow_redirects=True)
    r = client.get("/boxes/%d" % box)
    assert b"15 min" in r.data and b"Kickoff" in r.data and b"Agenda" in r.data


# ---------------------------------------------------------------- contacts / orgs
def test_contacts_and_already_contacted_warning(client):
    login(client)
    r = client.post("/contacts", data={"name": "New Person", "email": "new@example.com",
                                       "title": "CTO", "company": "NewCo"},
                    follow_redirects=True)
    assert b"New Person" in r.data
    # priya was a merge recipient in seed (status pending) -> not warned yet;
    # mark sent, then the warning appears
    with mp.app.app_context():
        mp.exec_sql("UPDATE merge_recipients SET status='sent' WHERE email='priya@acme.example'")
    r = client.get("/contacts")
    assert "already contacted" in r.data.decode()


def test_contact_enrich_stub(client):
    login(client)
    r = client.post("/contacts/1/enrich", follow_redirects=True)
    assert b"Enrichment updated" in r.data
    assert b"local stub" in r.data


def test_orgs(client):
    login(client)
    client.post("/orgs", data={"name": "TestOrg", "domain": "test.org",
                               "industry": "SaaS"}, follow_redirects=True)
    r = client.get("/orgs")
    assert b"TestOrg" in r.data


# ---------------------------------------------------------------- mail merge / tracking
def test_merge_render_and_preview(client):
    login(client)
    out = mp.render_merge("Hi {{first_name}} at {{company}}",
                          {"first_name": "Priya", "company": "Acme Corp"})
    assert out == "Hi Priya at Acme Corp"
    r = client.get("/merge/1/preview")
    assert b"Priya" in r.data


def test_merge_send_queues_outbox_and_pixel(client):
    login(client)
    with mp.app.app_context():
        # earlier tests may have flipped a recipient to 'sent'; reset to pending
        mp.exec_sql("UPDATE merge_recipients SET status='pending' WHERE merge_id=1")
    r = client.post("/merge/1/send", follow_redirects=True)
    assert b"queued" in r.data
    with mp.app.app_context():
        n = mp.q("SELECT COUNT(*) c FROM outbox WHERE merge_id=1", one=True)["c"]
        assert n == 3
        tok = mp.q("SELECT token FROM merge_recipients WHERE merge_id=1 LIMIT 1",
                   one=True)["token"]
    r = client.get("/t/%s.gif" % tok)
    assert r.status_code == 200 and r.mimetype == "image/gif"
    with mp.app.app_context():
        assert mp.q("SELECT opened FROM merge_recipients WHERE token=?", (tok,),
                    one=True)["opened"] == 1
    r = client.get("/c/%s?url=/dashboard" % tok, follow_redirects=False)
    assert r.status_code == 302


def test_merge_followups_send_and_stop_on_reply(client):
    login(client)
    with mp.app.app_context():
        mp.exec_sql("UPDATE merge_recipients SET status='sent', replied=0 WHERE merge_id=1")
        # backdate the merge's outbox sends so the 3-day follow-up is due
        mp.exec_sql("UPDATE outbox SET created_at=datetime('now','-5 days') WHERE merge_id=1")
        # one recipient replied -> must NOT get a follow-up
        mp.exec_sql("UPDATE merge_recipients SET replied=1 WHERE email='sara@initech.example'")
    r = client.post("/maintenance/send-followups", follow_redirects=True)
    assert b"follow-ups queued" in r.data
    with mp.app.app_context():
        n = mp.q("SELECT COUNT(*) c FROM outbox WHERE status='followup-demo'",
                 one=True)["c"]
        assert n == 2  # 3 sent, 1 replied -> 2 follow-ups
        assert mp.q("SELECT status FROM merge_recipients WHERE email='sara@initech.example'",
                    one=True)["status"] == "sent"


def test_form_ingest_creates_box(client):
    r = client.post("/integrations/forms/calendly",
                    json={"name": "Form Lead", "email": "lead@example.com",
                          "pipeline_id": 1})
    assert r.status_code == 201
    assert r.json["box_id"]
    r = client.post("/integrations/forms/nope", json={})
    assert r.status_code == 400


def test_api_pipeline_payload_and_scheduled_run(client):
    key = api_key()
    r = client.get("/api/v1/pipelines/1", headers={"X-API-Key": key})
    assert r.status_code == 200
    assert len(r.json["stages"]) >= 6 and len(r.json["boxes"]) >= 8
    login(client)
    r = client.post("/maintenance/run-scheduled", follow_redirects=True)
    assert r.status_code == 200


def test_snippets(client):
    login(client)
    client.post("/snippets", data={"name": "Test snippet", "subject": "Hi",
                                   "body": "Hello {{first_name}}", "shared": "1"},
                follow_redirects=True)
    r = client.get("/snippets")
    assert b"Test snippet" in r.data and b"Hello" in r.data


def test_snooze_split_share(client):
    login(client)
    client.post("/snooze", data={"thread_id": "thread-acme", "subject": "Re: Q1 pricing",
                                 "when": "24"}, follow_redirects=True)
    r = client.get("/snooze")
    assert b"thread-acme" in r.data
    r = client.post("/threads/thread-acme/split", data={"new_subject": "Split: pricing"},
                    follow_redirects=True)
    assert b"Thread split" in r.data
    r = client.post("/share/new", data={"thread_id": "thread-acme",
                                        "subject": "Re: Q1 pricing",
                                        "body": "Shared thread body"},
                    follow_redirects=True)
    assert r.status_code == 200 and b"Shared thread" in r.data


# ---------------------------------------------------------------- tasks / reports
def test_tasks_add_and_done(client):
    login(client)
    client.post("/tasks", data={"title": "Test task", "assignee": "admin@mailpipe.local",
                                "due": "2026-12-25"}, follow_redirects=True)
    r = client.get("/tasks")
    assert b"Test task" in r.data
    with mp.app.app_context():
        tid = mp.q("SELECT id FROM tasks WHERE title='Test task'", one=True)["id"]
    client.post("/tasks/%d/done" % tid, follow_redirects=True)
    r = client.get("/tasks")
    assert b"done" in r.data


def test_reports_math_and_exports(client):
    login(client)
    r = client.get("/reports")
    assert b"Funnel" in r.data and b"Total pipeline value" in r.data
    r = client.get("/reports/export/1")
    assert r.status_code == 200
    text = r.data.decode()
    assert "Acme Corp" in text and "Value" in text
    r = client.get("/export/contacts")
    assert b"priya@acme.example" in r.data.lower()


def test_csv_import(client):
    login(client)
    import io as _io
    data = {"pipeline_id": "2",
            "file": (_io.BytesIO(b"Box,Stage,Amount\nImported Fund,Meeting,5000\n"),
                     "import.csv")}
    r = client.post("/import", data=data, content_type="multipart/form-data",
                    follow_redirects=True)
    assert b"Imported 1 boxes" in r.data
    assert b"Imported Fund" in r.data


# ---------------------------------------------------------------- permissions
def test_viewer_cannot_create_pipeline(client):
    login(client, "viewer@mailpipe.local")
    r = client.post("/pipelines/new", data={"name": "Nope", "template": "blank"})
    assert r.status_code == 403
    r = client.get("/pipelines")
    assert r.status_code == 200


def test_team_page_admin_only(client):
    login(client, "teammate@mailpipe.local")
    assert client.get("/team").status_code == 403
    login(client)
    assert client.get("/team").status_code == 200


# ---------------------------------------------------------------- API / MCP
def test_api_requires_key(client):
    assert client.get("/api/v1/pipelines").status_code == 401


def test_api_crud_and_thread_endpoint(client):
    key = api_key()
    h = {"X-API-Key": key}
    r = client.get("/api/v1/pipelines", headers=h)
    assert r.status_code == 200 and len(r.json) >= 2
    r = client.post("/api/v1/pipelines/1/boxes", json={"name": "API Box"}, headers=h)
    assert r.status_code == 201
    bid = r.json["id"]
    with mp.app.app_context():
        stage = mp.q("SELECT id FROM stages WHERE pipeline_id=1 AND name='Closed Won'",
                     one=True)
    r = client.patch("/api/v1/boxes/%d" % bid, json={"stage_id": stage["id"]}, headers=h)
    assert r.status_code == 200 and r.json["stage_id"] == stage["id"]
    assert r.json["magic"]["days_in_stage"] == 0
    r = client.get("/api/v1/threads/thread-acme", headers=h)
    assert r.status_code == 200 and r.json["box"] is not None
    r = client.post("/api/v1/contacts", json={"name": "API Person",
                                              "email": "api@example.com"}, headers=h)
    assert r.status_code == 201


def test_mcp_endpoints(client):
    r = client.get("/mcp")
    assert r.status_code == 200 and len(r.json["tools"]) == 4
    r = client.post("/mcp", json={"method": "tools/list"})
    assert r.json["result"]["tools"][0]["name"] == "find_deals"
    r = client.post("/mcp", json={"method": "tools/call",
                                  "params": {"name": "find_deals",
                                             "arguments": {"pipeline_id": 1}}})
    assert len(r.json["result"]) >= 8
    r = client.post("/mcp", json={"method": "tools/call",
                                  "params": {"name": "pipeline_summary",
                                             "arguments": {"pipeline_id": 1}}})
    stages = {s["stage"]: s["count"] for s in r.json["result"]}
    assert stages.get("Closed Won", 0) >= 1


def test_automations_page_and_toggle(client):
    login(client)
    r = client.get("/automations")
    assert b"Auto follow-up on new box" in r.data
    client.post("/automations", data={"name": "Test rule", "trigger": "stage_changed",
                                     "action": "create_task", "cfg_title": "Check in"},
                follow_redirects=True)
    with mp.app.app_context():
        aid = mp.q("SELECT id FROM automations WHERE name='Test rule'", one=True)["id"]
    client.post("/automations/%d/toggle" % aid, follow_redirects=True)
    with mp.app.app_context():
        assert mp.q("SELECT enabled FROM automations WHERE id=?", (aid,),
                    one=True)["enabled"] == 0


# ---------------------------------------------------------------- extension
def test_extension_manifest_valid():
    base = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "extension"))
    man = json.load(open(os.path.join(base, "manifest.json")))
    assert man["manifest_version"] == 3
    assert man["name"].startswith("MailPipe")
    cs = man["content_scripts"][0]
    assert "https://mail.google.com/*" in cs["matches"]
    assert "content.js" in cs["js"]
    assert man["background"]["service_worker"] == "background.js"
    assert "storage" in man["permissions"]
    for f in ["content.js", "background.js", "popup.html", "popup.js",
              "sidebar.css", "README.md"]:
        assert os.path.exists(os.path.join(base, f)), f
    src = open(os.path.join(base, "content.js")).read()
    assert "/api/v1/threads/" in src and "mailpipe-sidebar" in src
    assert "mp-stage-list" in src and "ondrop" in src  # drag-and-drop kanban in Gmail
    assert "tagThreadList" in src and "/api/v1/threads" in src


def test_search_and_audit(client):
    login(client)
    r = client.get("/search?q=Acme")
    assert b"Acme Corp" in r.data
    r = client.get("/audit")
    assert r.status_code == 200


def test_send_later_and_inbound_webhook(client):
    login(client)
    r = client.post("/send-later",
                    data={"to_email": "later@example.com", "subject": "Hello later",
                          "body": "Scheduled body", "send_at": "2026-12-25T10:00"},
                    follow_redirects=True)
    assert b"scheduled" in r.data.lower()
    assert b"later@example.com" in r.data
    r = client.post("/webhooks/inbound/box_created",
                    json={"box_id": 1, "note": "from zapier"})
    assert r.status_code == 200 and r.json["ok"] is True


def _make_xlsx():
    """Build a minimal .xlsx in memory (stdlib zip + XML)."""
    import io as _io
    import zipfile as _zf
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                     '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                     '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
                     '</Types>')
    rels = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    wb = ('<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
          '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/></sheets></workbook>')
    ss = ('<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="5" uniqueCount="5">'
          '<si><t>Box</t></si><si><t>Stage</t></si><si><t>Amount</t></si>'
          '<si><t>Xlsx Fund</t></si><si><t>Meeting</t></si></sst>')
    sheet = ('<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
             '<c r="C1" t="s"><v>2</v></c></row>'
             '<row r="2"><c r="A2" t="s"><v>3</v></c><c r="B2" t="s"><v>4</v></c>'
             '<c r="C2"><v>7000</v></c></row></sheetData></worksheet>')
    buf = _io.BytesIO()
    with _zf.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/sharedStrings.xml", ss)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()


def test_xlsx_import(client):
    login(client)
    import io as _io
    data = {"pipeline_id": "2",
            "file": (_io.BytesIO(_make_xlsx()), "import.xlsx")}
    r = client.post("/import", data=data, content_type="multipart/form-data",
                    follow_redirects=True)
    assert b"Imported 1 boxes" in r.data
    assert b"Xlsx Fund" in r.data


def test_per_pipeline_role_enforced(client):
    login(client)
    # teammate (member) gets a viewer-only override on pipeline 1
    with mp.app.app_context():
        tm = mp.q("SELECT id FROM users WHERE email='teammate@mailpipe.local'", one=True)["id"]
    client.post("/pipelines/1/role", data={"user_id": tm, "role": "viewer"},
                follow_redirects=True)
    login(client, "teammate@mailpipe.local")
    r = client.post("/boxes/new", data={"pipeline_id": 1, "name": "Should be blocked"})
    assert r.status_code == 403
    # admin can still create
    login(client)
    r = client.post("/boxes/new", data={"pipeline_id": 1, "name": "Admin can create"},
                    follow_redirects=True)
    assert r.status_code == 200


def test_webhook_post_actually_delivered(client):
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    received = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(_json.loads(self.rfile.read(
                int(self.headers.get("Content-Length", 0)))))
            self.send_response(200)
            self.end_headers()
        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/hook" % srv.server_address[1]
    login(client)
    client.post("/webhooks", data={"url": url, "event": "box.stage_changed"},
                follow_redirects=True)
    with mp.app.app_context():
        box = mp.q("SELECT * FROM boxes WHERE name='Wayne Enterprises'", one=True)
        stage = mp.q("SELECT id FROM stages WHERE pipeline_id=1 AND name='Closed Won'",
                     one=True)
    client.post("/boxes/%d/move" % box["id"], data={"stage_id": stage["id"]},
                follow_redirects=True)
    srv.shutdown()
    assert received and received[0]["event"] == "box.stage_changed"
    assert received[0]["box_id"] == box["id"]


def test_idle_check_and_threads_endpoint(client):
    login(client)
    r = client.post("/maintenance/idle-check", follow_redirects=True)
    assert r.status_code == 200
    key = api_key()
    r = client.get("/api/v1/threads", headers={"X-API-Key": key})
    assert r.status_code == 200
    assert any(t["thread_id"] == "thread-acme" for t in r.json)


def test_account_export_and_billing_support_pages(client):
    login(client)
    r = client.get("/account/export")
    assert r.status_code == 200 and b"Sales Pipeline" in r.data
    assert b"free" in client.get("/billing").data.lower()
    assert client.get("/support").status_code == 200
    assert client.get("/ai").status_code == 200
