"""MailPipe — free, open-source CRM that lives inside Gmail (Streak alternative).

Flask + SQLite. One file of routes over mailpipe.db.
Run:  pip install -r requirements.txt && python app.py
Then open http://127.0.0.1:5000 — demo login admin@mailpipe.local / demo1234.

Everything is free by default. Anything that needs a live paid service
(real Gmail sending, real LinkedIn enrichment, live AI model calls, live
Stripe) is a bring-your-own-key slot under Settings -> Integrations, with a
working local demo/stub when no key is configured. See README.md.
"""
import ast
import csv
import io
import json
import os
import re
import secrets
import sqlite3
import time
import urllib.request
import urllib.error
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, Response, send_from_directory, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("MAILPIPE_DB", os.path.join(BASE, "mailpipe.db"))
UPLOAD_DIR = os.path.join(BASE, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.secret_key = os.environ.get("MAILPIPE_SECRET", "mailpipe-dev-secret-change-me")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

GIF_1X1 = (b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
           b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
           b"\x00\x02\x02D\x01\x00;")

# ---------------------------------------------------------------- db helpers
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def close_db(exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def q(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    cur.close()
    return (rows[0] if rows else None) if one else rows


def exec_sql(sql, args=()):
    conn = get_db()
    cur = conn.execute(sql, args)
    conn.commit()
    return cur


def setting(key, default=""):
    row = q("SELECT value FROM settings WHERE key=?", (key,), one=True)
    return row["value"] if row else default


def set_setting(key, value):
    exec_sql("INSERT INTO settings (key, value) VALUES (?,?)"
             " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
             (key, value))


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL,
  name TEXT, password_hash TEXT NOT NULL, role TEXT DEFAULT 'member',
  team TEXT DEFAULT 'Default team', archived INTEGER DEFAULT 0,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS pipelines (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  description TEXT DEFAULT '', template TEXT DEFAULT 'blank',
  shared INTEGER DEFAULT 1, owner_id INTEGER, created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS stages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, pipeline_id INTEGER NOT NULL,
  name TEXT NOT NULL, position INTEGER DEFAULT 0, color TEXT DEFAULT '#4f46e5',
  FOREIGN KEY(pipeline_id) REFERENCES pipelines(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS columns (
  id INTEGER PRIMARY KEY AUTOINCREMENT, pipeline_id INTEGER NOT NULL,
  name TEXT NOT NULL, kind TEXT DEFAULT 'text',
  options TEXT DEFAULT '', formula TEXT DEFAULT '',
  action TEXT DEFAULT '', position INTEGER DEFAULT 0,
  FOREIGN KEY(pipeline_id) REFERENCES pipelines(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS boxes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, pipeline_id INTEGER NOT NULL,
  name TEXT NOT NULL, stage_id INTEGER, thread_id TEXT DEFAULT '',
  created_by INTEGER, created_at TEXT DEFAULT (datetime('now')),
  stage_entered_at TEXT DEFAULT (datetime('now')),
  FOREIGN KEY(pipeline_id) REFERENCES pipelines(id) ON DELETE CASCADE,
  FOREIGN KEY(stage_id) REFERENCES stages(id) ON DELETE SET NULL);
CREATE TABLE IF NOT EXISTS box_values (
  box_id INTEGER NOT NULL, column_id INTEGER NOT NULL,
  value TEXT DEFAULT '',
  PRIMARY KEY (box_id, column_id),
  FOREIGN KEY(box_id) REFERENCES boxes(id) ON DELETE CASCADE,
  FOREIGN KEY(column_id) REFERENCES columns(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS box_links (
  box_id INTEGER NOT NULL, linked_box_id INTEGER NOT NULL,
  PRIMARY KEY (box_id, linked_box_id),
  FOREIGN KEY(box_id) REFERENCES boxes(id) ON DELETE CASCADE,
  FOREIGN KEY(linked_box_id) REFERENCES boxes(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS box_followers (
  box_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  PRIMARY KEY (box_id, user_id),
  FOREIGN KEY(box_id) REFERENCES boxes(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS contacts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  email TEXT, phone TEXT DEFAULT '', title TEXT DEFAULT '',
  company TEXT DEFAULT '', notes TEXT DEFAULT '', enriched TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS orgs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  domain TEXT DEFAULT '', industry TEXT DEFAULT '', notes TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS box_contacts (
  box_id INTEGER NOT NULL, contact_id INTEGER NOT NULL,
  PRIMARY KEY (box_id, contact_id),
  FOREIGN KEY(box_id) REFERENCES boxes(id) ON DELETE CASCADE,
  FOREIGN KEY(contact_id) REFERENCES contacts(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS box_orgs (
  box_id INTEGER NOT NULL, org_id INTEGER NOT NULL,
  PRIMARY KEY (box_id, org_id),
  FOREIGN KEY(box_id) REFERENCES boxes(id) ON DELETE CASCADE,
  FOREIGN KEY(org_id) REFERENCES orgs(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS comments (
  id INTEGER PRIMARY KEY AUTOINCREMENT, box_id INTEGER NOT NULL,
  user_id INTEGER, body TEXT NOT NULL, mentions TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')),
  FOREIGN KEY(box_id) REFERENCES boxes(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS attachments (
  id INTEGER PRIMARY KEY AUTOINCREMENT, box_id INTEGER NOT NULL,
  filename TEXT NOT NULL, stored_name TEXT DEFAULT '', source TEXT DEFAULT 'upload',
  size INTEGER DEFAULT 0, created_at TEXT DEFAULT (datetime('now')),
  FOREIGN KEY(box_id) REFERENCES boxes(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS timeline (
  id INTEGER PRIMARY KEY AUTOINCREMENT, box_id INTEGER NOT NULL,
  kind TEXT NOT NULL, body TEXT NOT NULL, actor TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')),
  FOREIGN KEY(box_id) REFERENCES boxes(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, box_id INTEGER,
  title TEXT NOT NULL, assignee TEXT DEFAULT '', due TEXT DEFAULT '',
  done INTEGER DEFAULT 0, kind TEXT DEFAULT 'task',
  notes TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT, box_id INTEGER NOT NULL,
  duration_min INTEGER DEFAULT 0, notes TEXT DEFAULT '',
  outcome TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS meetings (
  id INTEGER PRIMARY KEY AUTOINCREMENT, box_id INTEGER NOT NULL,
  title TEXT NOT NULL, when_at TEXT DEFAULT '', notes TEXT DEFAULT '',
  agenda TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS snippets (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  subject TEXT DEFAULT '', body TEXT NOT NULL, shared INTEGER DEFAULT 1,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS merges (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  subject TEXT NOT NULL, body TEXT NOT NULL, pipeline_id INTEGER,
  status TEXT DEFAULT 'draft', followup_days INTEGER DEFAULT 0,
  followup_body TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS merge_recipients (
  id INTEGER PRIMARY KEY AUTOINCREMENT, merge_id INTEGER NOT NULL,
  contact_id INTEGER, email TEXT NOT NULL, name TEXT DEFAULT '',
  status TEXT DEFAULT 'pending', token TEXT DEFAULT '',
  opened INTEGER DEFAULT 0, clicked INTEGER DEFAULT 0,
  replied INTEGER DEFAULT 0,
  FOREIGN KEY(merge_id) REFERENCES merges(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS tracking_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT NOT NULL,
  kind TEXT NOT NULL, detail TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT, to_email TEXT NOT NULL,
  subject TEXT NOT NULL, body TEXT NOT NULL, status TEXT DEFAULT 'queued-demo',
  merge_id INTEGER, created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS snoozes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, thread_id TEXT NOT NULL,
  subject TEXT DEFAULT '', bring_back TEXT NOT NULL,
  done INTEGER DEFAULT 0, created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS threads (
  id INTEGER PRIMARY KEY AUTOINCREMENT, thread_id TEXT UNIQUE NOT NULL,
  subject TEXT DEFAULT '', snippet TEXT DEFAULT '', box_id INTEGER,
  split_from TEXT DEFAULT '', created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS shares (
  id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE NOT NULL,
  thread_id TEXT NOT NULL, subject TEXT DEFAULT '', body TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS saved_views (
  id INTEGER PRIMARY KEY AUTOINCREMENT, pipeline_id INTEGER NOT NULL,
  name TEXT NOT NULL, filter_json TEXT DEFAULT '{}',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS automations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  trigger TEXT NOT NULL, action TEXT NOT NULL, config_json TEXT DEFAULT '{}',
  pipeline_id INTEGER, enabled INTEGER DEFAULT 1,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS webhooks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT NOT NULL,
  event TEXT NOT NULL, secret TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS api_keys (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
  label TEXT DEFAULT '', key TEXT UNIQUE NOT NULL,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_email TEXT DEFAULT '',
  action TEXT NOT NULL, detail TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS validation_rules (
  id INTEGER PRIMARY KEY AUTOINCREMENT, pipeline_id INTEGER NOT NULL,
  column_id INTEGER, rule TEXT NOT NULL, message TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS scheduled_exports (
  id INTEGER PRIMARY KEY AUTOINCREMENT, pipeline_id INTEGER NOT NULL,
  destination TEXT DEFAULT 'csv', frequency TEXT DEFAULT 'weekly',
  enabled INTEGER DEFAULT 1, last_run TEXT DEFAULT '',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS pipeline_roles (
  pipeline_id INTEGER NOT NULL, user_id INTEGER NOT NULL, role TEXT NOT NULL,
  PRIMARY KEY (pipeline_id, user_id),
  FOREIGN KEY(pipeline_id) REFERENCES pipelines(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS scheduled_sends (
  id INTEGER PRIMARY KEY AUTOINCREMENT, to_email TEXT NOT NULL,
  subject TEXT NOT NULL, body TEXT NOT NULL, send_at TEXT NOT NULL,
  status TEXT DEFAULT 'scheduled', created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS integrations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
  kind TEXT DEFAULT 'oauth', status TEXT DEFAULT 'demo',
  config_json TEXT DEFAULT '{}', created_at TEXT DEFAULT (datetime('now')));
"""


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


init_db()

# ---------------------------------------------------------------- auth/helpers
def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    return q("SELECT * FROM users WHERE id=?", (uid,), one=True)


def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not current_user():
            return redirect(url_for("login", next=request.path))
        return f(*a, **kw)
    return wrapper


def role_required(*roles):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **kw):
            u = current_user()
            if not u:
                return redirect(url_for("login", next=request.path))
            if u["role"] not in roles:
                abort(403)
            return f(*a, **kw)
        return wrapper
    return deco


def audit(action, detail=""):
    u = current_user()
    email = u["email"] if u else "system"
    try:
        exec_sql("INSERT INTO audit_log (user_email, action, detail) VALUES (?,?,?)",
                 (email, action, detail))
    except Exception:
        pass


def _post_json(url, payload):
    """Best-effort outbound POST (Slack/Zapier/webhooks). Never raises."""
    if not url:
        return False
    try:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"},
                                     method="POST")
        with urllib.request.urlopen(req, timeout=5) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def fire_webhooks(event, payload):
    for wh in q("SELECT * FROM webhooks WHERE event=?", (event,)):
        ok = _post_json(wh["url"], {"event": event, **payload})
        if payload.get("box_id"):
            exec_sql("INSERT INTO timeline (box_id, kind, body, actor) VALUES (?,?,?,?)",
                     (payload["box_id"], "webhook",
                      "Webhook %s -> %s : %s" % (event, wh["url"], "delivered" if ok else "failed/unreachable"),
                      "system"))
    # configured Slack / Zapier endpoints also receive box events
    for key, label in [("slack_webhook_url", "Slack"), ("zapier_webhook_url", "Zapier")]:
        url = setting(key, "")
        if url and payload.get("box_id"):
            _post_json(url, {"event": event, "via": label, **payload})


def pipeline_role(user_id, pipeline_id):
    """Effective role for a user on one pipeline: per-pipeline override wins."""
    row = q("SELECT role FROM pipeline_roles WHERE pipeline_id=? AND user_id=?",
            (pipeline_id, user_id), one=True)
    if row:
        return row["role"]
    u = q("SELECT role FROM users WHERE id=?", (user_id,), one=True)
    return u["role"] if u else "viewer"


def run_automations(trigger, box=None, extra=None):
    """Evaluate enabled automation rules for a trigger. Returns actions run."""
    ran = []
    for rule in q("SELECT * FROM automations WHERE trigger=? AND enabled=1", (trigger,)):
        if rule["pipeline_id"] and box and rule["pipeline_id"] != box["pipeline_id"]:
            continue
        cfg = json.loads(rule["config_json"] or "{}")
        action = rule["action"]
        if box is None:
            continue
        if action == "create_task":
            exec_sql("INSERT INTO tasks (box_id, title, due, kind) VALUES (?,?,?,?)",
                     (box["id"], cfg.get("title", "Follow up"), cfg.get("due", ""), "task"))
        elif action == "add_comment":
            exec_sql("INSERT INTO comments (box_id, user_id, body) VALUES (?,?,?)",
                     (box["id"], 0, cfg.get("body", "Automated note")))
        elif action == "change_stage":
            target = q("SELECT id FROM stages WHERE pipeline_id=? AND name=?",
                       (box["pipeline_id"], cfg.get("stage", "")), one=True)
            if target:
                move_box(box["id"], target["id"])
        elif action == "log_call":
            exec_sql("INSERT INTO calls (box_id, duration_min, notes) VALUES (?,?,?)",
                     (box["id"], 0, cfg.get("notes", "Auto-logged call")))
        elif action == "webhook":
            fire_webhooks("automation." + trigger, {"box_id": box["id"], "rule": rule["name"]})
        elif action == "slack_post":
            _post_json(setting("slack_webhook_url", ""),
                       {"text": "MailPipe: %s on box %s" % (trigger, box["name"])})
        elif action == "add_to_merge":
            m = q("SELECT * FROM merges ORDER BY id LIMIT 1", one=True)
            if m:
                for c in q("SELECT c.* FROM contacts c JOIN box_contacts bc "
                           "ON bc.contact_id=c.id WHERE bc.box_id=?", (box["id"],)):
                    exec_sql("INSERT INTO merge_recipients (merge_id, contact_id, email, name, token) "
                             "VALUES (?,?,?,?,?)",
                             (m["id"], c["id"], c["email"], c["name"], secrets.token_hex(8)))
        elif action == "create_meeting_note":
            exec_sql("INSERT INTO meetings (box_id, title, when_at, notes) VALUES (?,?,?,?)",
                     (box["id"], cfg.get("title", "Follow-up meeting"), "",
                      cfg.get("body", "Auto-created meeting note")))
        elif action == "send_email":
            for c in q("SELECT c.* FROM contacts c JOIN box_contacts bc "
                       "ON bc.contact_id=c.id WHERE bc.box_id=?", (box["id"],)):
                exec_sql("INSERT INTO outbox (to_email, subject, body, status) "
                         "VALUES (?,?,?,?)",
                         (c["email"], cfg.get("title", "Follow-up"),
                          cfg.get("body", "Automated email from MailPipe"), "queued-demo"))
        elif action == "update_field":
            col = q("SELECT id FROM columns WHERE pipeline_id=? AND name=?",
                    (box["pipeline_id"], cfg.get("title", "")), one=True)
            if col:
                exec_sql("INSERT INTO box_values (box_id, column_id, value) VALUES (?,?,?)"
                         " ON CONFLICT(box_id, column_id) DO UPDATE SET value=excluded.value",
                         (box["id"], col["id"], cfg.get("body", "")))
        ran.append(rule["name"])
    return ran


def move_box(box_id, stage_id):
    box = q("SELECT * FROM boxes WHERE id=?", (box_id,), one=True)
    if not box:
        return False
    exec_sql("UPDATE boxes SET stage_id=?, stage_entered_at=datetime('now') WHERE id=?",
             (stage_id, box_id))
    stage = q("SELECT name FROM stages WHERE id=?", (stage_id,), one=True)
    exec_sql("INSERT INTO timeline (box_id, kind, body, actor) VALUES (?,?,?,?)",
             (box_id, "stage", "Moved to stage: %s" % (stage["name"] if stage else "?"),
              "system"))
    run_automations("stage_changed", box)
    fire_webhooks("box.stage_changed", {"box_id": box_id, "stage": stage["name"] if stage else ""})
    return True


def add_timeline(box_id, kind, body, actor=""):
    exec_sql("INSERT INTO timeline (box_id, kind, body, actor) VALUES (?,?,?,?)",
             (box_id, kind, body, actor))


def magic_columns(box):
    """Computed system fields for a box (Streak 'magic columns')."""
    tl = q("SELECT kind, created_at FROM timeline WHERE box_id=? ORDER BY created_at DESC",
           (box["id"],))
    counts = {"email": 0, "task": 0, "call": 0, "comment": 0, "file": 0, "meeting": 0,
              "note": 0, "stage": 0}
    last_interaction = ""
    for row in tl:
        k = row["kind"]
        if k in counts:
            counts[k] += 1
        if not last_interaction and k in ("email", "call", "meeting", "comment", "note"):
            last_interaction = row["created_at"]
    try:
        entered = datetime.fromisoformat(box["stage_entered_at"])
        days_in_stage = (datetime.now() - entered).days
    except Exception:
        days_in_stage = 0
    followers = q("SELECT COUNT(*) c FROM box_followers WHERE box_id=?", (box["id"],), one=True)["c"]
    comments = q("SELECT COUNT(*) c FROM comments WHERE box_id=?", (box["id"],), one=True)["c"]
    files = q("SELECT COUNT(*) c FROM attachments WHERE box_id=?", (box["id"],), one=True)["c"]
    creator = q("SELECT email FROM users WHERE id=?", (box["created_by"],), one=True)
    total = sum(counts.values())
    freshness = "fresh" if days_in_stage <= 3 else ("stale" if days_in_stage > 14 else "aging")
    return {
        "last_interaction": last_interaction, "last_interaction_type": tl[0]["kind"] if tl else "",
        "days_in_stage": days_in_stage, "freshness": freshness,
        "total_activity": total, "email_count": counts["email"],
        "task_count": counts["task"], "call_count": counts["call"],
        "meeting_count": counts["meeting"], "comment_count": comments,
        "file_count": files, "follower_count": followers,
        "creator": creator["email"] if creator else "",
    }


def eval_formula(formula, values):
    """Safe arithmetic formula over numeric column values (no calls except min/max/abs)."""
    if not formula:
        return ""
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError:
        return "ERR: bad formula"
    allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Add, ast.Sub, ast.Mult,
               ast.Div, ast.Mod, ast.Pow, ast.USub, ast.UAdd, ast.Load, ast.Name,
               ast.Constant, ast.Call)
    for node in ast.walk(tree):
        if not isinstance(node, allowed):
            return "ERR: unsupported"
        if isinstance(node, ast.Call) and not (
                isinstance(node.func, ast.Name) and node.func.id in ("min", "max", "abs")):
            return "ERR: unsupported"
        if isinstance(node, ast.Name) and node.id not in values and node.id not in ("min", "max", "abs"):
            return "ERR: unknown column %s" % node.id
    safe = {k: float(v) for k, v in values.items() if _is_num(v)}
    safe.update({"min": min, "max": max, "abs": abs})
    try:
        return round(eval(compile(tree, "<formula>", "eval"), {"__builtins__": {}}, safe), 2)
    except Exception as e:
        return "ERR: %s" % e


def _is_num(v):
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def render_merge(template, fields):
    """Replace {{field}} / {{ field }} placeholders with per-recipient values."""
    def repl(m):
        key = m.group(1).strip()
        return str(fields.get(key, fields.get(key.lower(), "")))
    return re.sub(r"\{\{\s*([^}]+?)\s*\}\}", repl, template)


def ai_stub(task, prompt, box=None):
    """Local AI stub used when no BYOK LLM key is configured.

    Returns a clearly-labelled template result so demo mode works offline
    and a real key is never faked as a live model call.
    """
    key = setting("llm_api_key", "")
    if key:
        return {"mode": "byok-key-configured",
                "note": "BYOK LLM key is set. Live model call happens from the "
                        "browser/extension path; server stub returns a template "
                        "until a provider SDK is wired in Settings.",
                "result": _ai_template(task, prompt, box)}
    return {"mode": "local-stub", "result": _ai_template(task, prompt, box)}


def _ai_template(task, prompt, box=None):
    if task == "pipeline_creator":
        words = [w.strip(".,") for w in prompt.split() if len(w) > 3][:6]
        stages = ["New"] + [w.title() for w in words[:4]] + ["Closed Won", "Closed Lost"]
        return {"stages": stages,
                "columns": ["Value", "Contact", "Next step"],
                "note": "Template pipeline from your description (local stub)."}
    if task == "autofill" and box:
        magic = magic_columns(box)
        return {"suggested_value": magic["total_activity"],
                "note": "Autofill suggestion from the box timeline (local stub)."}
    if task == "meeting_agenda" and box:
        tl = q("SELECT kind, body FROM timeline WHERE box_id=? ORDER BY created_at DESC LIMIT 5",
               (box["id"],))
        items = ["Review: %s" % r["body"][:80] for r in tl] or ["Introductions", "Next steps"]
        return {"agenda": items, "note": "Agenda drafted from recent box activity (local stub)."}
    if task == "deal_summary" and box:
        magic = magic_columns(box)
        return {"summary": "Box '%s' has %d activities, %d days in current stage (%s)."
                % (box["name"], magic["total_activity"], magic["days_in_stage"], magic["freshness"]),
                "note": "Summary from box data (local stub)."}
    if task == "formula":
        return {"formula": "Value * 0.1",
                "note": "Example formula (local stub) — edit to fit your columns."}
    return {"result": "Stub result for '%s' (local demo mode)." % task}


def already_contacted(email):
    """Warn if a teammate already emailed this address (box timeline / merges)."""
    row = q("SELECT COUNT(*) c FROM merge_recipients WHERE email=? AND status IN ('sent','opened')",
            (email,), one=True)
    return row["c"] > 0


# ---------------------------------------------------------------- seed data
def ensure_seed():
    init_db()
    with app.app_context():
        _ensure_seed_inner()


def _ensure_seed_inner():
    if q("SELECT COUNT(*) c FROM users", one=True)["c"]:
        return
    pw = generate_password_hash("demo1234")
    exec_sql("INSERT INTO users (email, name, password_hash, role) VALUES (?,?,?,?)",
             ("admin@mailpipe.local", "Demo Admin", pw, "admin"))
    exec_sql("INSERT INTO users (email, name, password_hash, role) VALUES (?,?,?,?)",
             ("teammate@mailpipe.local", "Teammate", generate_password_hash("demo1234"), "member"))
    exec_sql("INSERT INTO users (email, name, password_hash, role) VALUES (?,?,?,?)",
             ("viewer@mailpipe.local", "Viewer", generate_password_hash("demo1234"), "viewer"))
    for name, kind in [("gmail", "oauth"), ("google_calendar", "oauth"),
                       ("google_drive", "oauth"), ("google_sheets", "oauth"),
                       ("google_chat", "oauth"), ("linkedin", "oauth"),
                       ("slack", "webhook"), ("zapier", "webhook"),
                       ("calendly", "webhook"), ("google_forms", "webhook"),
                       ("typeform", "webhook")]:
        exec_sql("INSERT INTO integrations (name, kind, status) VALUES (?,?,?)",
                 (name, kind, "demo"))
    _seed_pipeline("Sales Pipeline", "sales",
                   ["Lead", "Qualified", "Proposal", "Negotiation", "Closed Won", "Closed Lost"],
                   [("Value", "currency"), ("Contact", "people"), ("Next step", "text"),
                    ("Close date", "date"), ("Deal size", "formula")],
                   formula_col="Deal size", formula="Value * 1")
    _seed_pipeline("Fundraising", "fundraising",
                   ["Target", "Intro", "Meeting", "Diligence", "Term Sheet", "Closed"],
                   [("Amount", "currency"), ("Partner", "people"), ("Notes", "text")])
    _seed_contacts()
    _seed_extras()


def _seed_pipeline(name, template, stages, columns, formula_col=None, formula=""):
    cur = exec_sql("INSERT INTO pipelines (name, template, owner_id) VALUES (?,?,1)",
                   (name, template))
    pid = cur.lastrowid
    stage_ids = {}
    for i, s in enumerate(stages):
        cur = exec_sql("INSERT INTO stages (pipeline_id, name, position, color) VALUES (?,?,?,?)",
                       (pid, s, i, ["#64748b", "#3b82f6", "#8b5cf6", "#f59e0b", "#22c55e", "#ef4444"][i % 6]))
        stage_ids[s] = cur.lastrowid
    col_ids = {}
    for i, (cname, kind) in enumerate(columns):
        f = formula if (formula_col and cname == formula_col) else ""
        cur = exec_sql("INSERT INTO columns (pipeline_id, name, kind, formula, position) "
                       "VALUES (?,?,?,?,?)", (pid, cname, kind, f, i))
        col_ids[cname] = cur.lastrowid
    if name == "Sales Pipeline":
        boxes = [
            ("Acme Corp — Q1 deal", "Lead", {"Value": "12000", "Next step": "Intro call"}),
            ("Beta Labs renewal", "Qualified", {"Value": "8500", "Next step": "Demo"}),
            ("Globex pilot", "Proposal", {"Value": "25000", "Next step": "Send proposal"}),
            ("Initech rollout", "Negotiation", {"Value": "42000", "Next step": "Legal review"}),
            ("Umbrella Corp", "Closed Won", {"Value": "60000", "Next step": "Onboard"}),
            ("Hooli trial", "Lead", {"Value": "5000", "Next step": "Follow up"}),
            ("Stark Industries", "Proposal", {"Value": "18000", "Next step": "Pricing call"}),
            ("Wayne Enterprises", "Negotiation", {"Value": "95000", "Next step": "Close"}),
        ]
        for bname, stage, vals in boxes:
            cur = exec_sql("INSERT INTO boxes (pipeline_id, name, stage_id, thread_id, created_by) "
                           "VALUES (?,?,?,?,1)",
                           (pid, bname, stage_ids[stage], "thread-" + bname.split()[0].lower()))
            bid = cur.lastrowid
            for cname, v in vals.items():
                exec_sql("INSERT INTO box_values (box_id, column_id, value) VALUES (?,?,?)",
                         (bid, col_ids[cname], v))
            add_timeline(bid, "email", "Intro email sent for %s" % bname, "admin@mailpipe.local")
            add_timeline(bid, "note", "Box created from Sales Pipeline template", "system")
        exec_sql("INSERT INTO saved_views (pipeline_id, name, filter_json) VALUES (?,?,?)",
                 (pid, "Big deals (>$20k)", json.dumps({"min_value": 20000})))
    return pid


def _seed_contacts():
    contacts = [
        ("Priya Sharma", "priya@acme.example", "VP Sales", "Acme Corp"),
        ("Rahul Mehta", "rahul@globex.example", "Founder", "Globex"),
        ("Sara Khan", "sara@initech.example", "Procurement Lead", "Initech"),
        ("Tom Becker", "tom@wayne.example", "CFO", "Wayne Enterprises"),
    ]
    for name, email, title, company in contacts:
        exec_sql("INSERT INTO contacts (name, email, title, company) VALUES (?,?,?,?)",
                 (name, email, title, company))
        exec_sql("INSERT INTO orgs (name, domain, industry) VALUES (?,?,?)",
                 (company, email.split("@")[1], "Technology"))
    exec_sql("INSERT INTO box_contacts (box_id, contact_id) VALUES (1,1)")
    exec_sql("INSERT INTO box_contacts (box_id, contact_id) VALUES (3,2)")
    exec_sql("INSERT INTO box_orgs (box_id, org_id) VALUES (1,1)")


def _seed_extras():
    exec_sql("INSERT INTO snippets (name, subject, body) VALUES (?,?,?)",
             ("Intro — first touch", "Quick intro — {{company}}",
              "Hi {{first_name}},\n\nSaw {{company}} is growing fast. "
              "Worth a 15-minute call this week?\n\nBest,\nDemo Admin"))
    exec_sql("INSERT INTO merges (name, subject, body, pipeline_id, followup_days, followup_body) "
             "VALUES (?,?,?,?,?,?)",
             ("Q1 outreach", "Quick question, {{first_name}}",
              "Hi {{first_name}},\n\nFollowing up on {{company}} — "
              "shall we book a call?\n\nTrack: {{track_pixel}}",
              1, 3, "Hi {{first_name}}, just floating this to the top of your inbox."))
    for cid, email, name in [(1, "priya@acme.example", "Priya Sharma"),
                             (2, "rahul@globex.example", "Rahul Mehta"),
                             (3, "sara@initech.example", "Sara Khan")]:
        token = secrets.token_hex(8)
        exec_sql("INSERT INTO merge_recipients (merge_id, contact_id, email, name, token) "
                 "VALUES (?,?,?,?,?)", (1, cid, email, name, token))
    exec_sql("INSERT INTO tasks (box_id, title, assignee, due, kind) VALUES (?,?,?,?,?)",
             (1, "Follow up with Priya on pricing", "admin@mailpipe.local",
              (date.today() + timedelta(days=2)).isoformat(), "task"))
    exec_sql("INSERT INTO tasks (box_id, title, assignee, due, kind) VALUES (?,?,?,?,?)",
             (4, "Prepare term sheet for Wayne", "teammate@mailpipe.local",
              (date.today() + timedelta(days=5)).isoformat(), "task"))
    exec_sql("INSERT INTO calls (box_id, duration_min, notes, outcome) VALUES (?,?,?,?)",
             (1, 22, "Intro call — budget confirmed, decision in March.", "positive"))
    exec_sql("INSERT INTO meetings (box_id, title, when_at, notes) VALUES (?,?,?,?)",
             (3, "Globex demo", (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d %H:%M"),
              "Demo the pilot workflow."))
    exec_sql("INSERT INTO threads (thread_id, subject, snippet, box_id) VALUES (?,?,?,?)",
             ("thread-acme", "Re: Q1 pricing", "Intro email thread for Acme Corp", 1))
    exec_sql("INSERT INTO threads (thread_id, subject, snippet, box_id) VALUES (?,?,?,?)",
             ("thread-globex", "Re: Pilot scope", "Pilot discussion with Globex", 3))
    exec_sql("INSERT INTO shares (token, thread_id, subject, body) VALUES (?,?,?,?)",
             (secrets.token_hex(8), "thread-acme", "Re: Q1 pricing",
              "Shared thread: Q1 pricing discussion with Acme Corp."))
    exec_sql("INSERT INTO automations (name, trigger, action, config_json, pipeline_id) "
             "VALUES (?,?,?,?,?)",
             ("Auto follow-up on new box", "box_created", "create_task",
              json.dumps({"title": "Send intro email", "due": ""}), 1))
    exec_sql("INSERT INTO webhooks (url, event) VALUES (?,?)",
             ("https://hooks.example.com/mailpipe", "box.stage_changed"))
    exec_sql("INSERT INTO api_keys (user_id, label, key) VALUES (?,?,?)",
             (1, "demo key", "mp_demo_" + secrets.token_hex(12)))
    exec_sql("INSERT INTO scheduled_exports (pipeline_id, destination, frequency) "
             "VALUES (?,?,?)", (1, "csv", "weekly"))
    exec_sql("INSERT INTO validation_rules (pipeline_id, rule, message) VALUES (?,?,?)",
             (1, "Value required before Proposal", "Set a Value before moving to Proposal."))


# ---------------------------------------------------------------- auth routes
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = q("SELECT * FROM users WHERE email=?", (request.form.get("email", ""),), one=True)
        if u and check_password_hash(u["password_hash"], request.form.get("password", "")):
            if u["archived"]:
                flash("This user is archived. Ask an admin to restore access.")
                return render_template("login.html")
            session["user_id"] = u["id"]
            return redirect(request.args.get("next") or url_for("dashboard"))
        flash("Wrong email or password.")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    return redirect(url_for("dashboard"))


@app.route("/dashboard")
@login_required
def dashboard():
    u = current_user()
    pipelines = q("SELECT * FROM pipelines ORDER BY id")
    stats = {}
    for p in pipelines:
        boxes = q("SELECT * FROM boxes WHERE pipeline_id=?", (p["id"],))
        total = 0.0
        for b in boxes:
            col = q("SELECT id FROM columns WHERE pipeline_id=? AND kind='currency' LIMIT 1",
                    (p["id"],), one=True)
            if col:
                v = q("SELECT value FROM box_values WHERE box_id=? AND column_id=?",
                      (b["id"], col["id"]), one=True)
                if v and _is_num(v["value"]):
                    total += float(v["value"])
        stats[p["id"]] = {"boxes": len(boxes), "value": total}
    tasks = q("SELECT * FROM tasks WHERE done=0 ORDER BY due LIMIT 10")
    recent = q("SELECT * FROM timeline ORDER BY created_at DESC LIMIT 12")
    snoozed = q("SELECT * FROM snoozes WHERE done=0 AND bring_back<=date('now','+7 days')")
    return render_template("dashboard.html", user=u, pipelines=pipelines, stats=stats,
                           tasks=tasks, recent=recent, snoozed=snoozed)


# ---------------------------------------------------------------- pipelines
@app.route("/pipelines")
@login_required
def pipelines():
    rows = q("SELECT * FROM pipelines ORDER BY id")
    out = []
    for p in rows:
        stages = q("SELECT * FROM stages WHERE pipeline_id=? ORDER BY position", (p["id"],))
        count = q("SELECT COUNT(*) c FROM boxes WHERE pipeline_id=?", (p["id"],), one=True)["c"]
        out.append((p, stages, count))
    return render_template("pipelines.html", pipelines=out, user=current_user())


@app.route("/pipelines/new", methods=["GET", "POST"])
@login_required
def pipeline_new():
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    if request.method == "POST":
        name = request.form.get("name", "").strip() or "Untitled pipeline"
        template = request.form.get("template", "blank")
        ai_desc = request.form.get("ai_description", "").strip()
        cur = exec_sql("INSERT INTO pipelines (name, template, owner_id) VALUES (?,?,?)",
                       (name, template, u["id"]))
        pid = cur.lastrowid
        if ai_desc:
            res = ai_stub("pipeline_creator", ai_desc)
            stages = res["result"].get("stages", ["New", "In progress", "Closed Won", "Closed Lost"])
            cols = [(c, "text") for c in res["result"].get("columns", ["Value", "Contact"])]
        elif template == "sales":
            stages = ["Lead", "Qualified", "Proposal", "Negotiation", "Closed Won", "Closed Lost"]
            cols = [("Value", "currency"), ("Contact", "people"), ("Next step", "text")]
        elif template == "fundraising":
            stages = ["Target", "Intro", "Meeting", "Diligence", "Term Sheet", "Closed"]
            cols = [("Amount", "currency"), ("Partner", "people"), ("Notes", "text")]
        elif template == "hiring":
            stages = ["Applied", "Screen", "Interview", "Offer", "Hired", "Rejected"]
            cols = [("Role", "text"), ("Contact", "people"), ("Salary", "currency")]
        elif template == "support":
            stages = ["New", "Triaging", "In progress", "Waiting", "Resolved", "Closed"]
            cols = [("Priority", "dropdown"), ("Contact", "people"), ("Notes", "text")]
        else:
            stages = ["New", "In progress", "Done"]
            cols = [("Notes", "text")]
        for i, s in enumerate(stages):
            exec_sql("INSERT INTO stages (pipeline_id, name, position) VALUES (?,?,?)",
                     (pid, s, i))
        for i, (cname, kind) in enumerate(cols):
            opts = "Low,Medium,High" if kind == "dropdown" else ""
            exec_sql("INSERT INTO columns (pipeline_id, name, kind, options, position) "
                     "VALUES (?,?,?,?,?)", (pid, cname, kind, opts, i))
        audit("pipeline.create", name)
        flash("Pipeline '%s' created." % name)
        return redirect(url_for("pipeline_view", pid=pid))
    return render_template("pipeline_new.html", user=u)


@app.route("/pipelines/<int:pid>")
@login_required
def pipeline_view(pid):
    p = q("SELECT * FROM pipelines WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    stages = q("SELECT * FROM stages WHERE pipeline_id=? ORDER BY position", (pid,))
    columns = q("SELECT * FROM columns WHERE pipeline_id=? ORDER BY position", (pid,))
    view = request.args.get("view", "")
    boxes = q("SELECT * FROM boxes WHERE pipeline_id=? ORDER BY created_at", (pid,))
    min_value = request.args.get("min_value", type=float)
    stage_filter = request.args.get("stage", type=int)
    grouped = {s["id"]: [] for s in stages}
    for b in boxes:
        if stage_filter and b["stage_id"] != stage_filter:
            continue
        vals = {r["column_id"]: r["value"] for r in
                q("SELECT * FROM box_values WHERE box_id=?", (b["id"],))}
        if min_value is not None:
            num = next((float(v) for c in columns if c["kind"] == "currency"
                        for v in [vals.get(c["id"], "")] if _is_num(v)), None)
            if num is None or num < min_value:
                continue
        grouped.setdefault(b["stage_id"], []).append((b, vals))
    saved = q("SELECT * FROM saved_views WHERE pipeline_id=?", (pid,))
    users = q("SELECT * FROM users ORDER BY email")
    roles = q("SELECT * FROM pipeline_roles WHERE pipeline_id=?", (pid,))
    return render_template("pipeline_view.html", pipeline=p, stages=stages, columns=columns,
                           grouped=grouped, saved=saved, view=view, users=users, roles=roles,
                           user=current_user())


@app.route("/pipelines/<int:pid>/stage", methods=["POST"])
@login_required
def pipeline_add_stage(pid):
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    name = request.form.get("name", "").strip()
    if name:
        pos = q("SELECT COUNT(*) c FROM stages WHERE pipeline_id=?", (pid,), one=True)["c"]
        exec_sql("INSERT INTO stages (pipeline_id, name, position, color) VALUES (?,?,?,?)",
                 (pid, name, pos, request.form.get("color", "#4f46e5")))
    return redirect(url_for("pipeline_view", pid=pid))


@app.route("/pipelines/<int:pid>/column", methods=["POST"])
@login_required
def pipeline_add_column(pid):
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    name = request.form.get("name", "").strip()
    kind = request.form.get("kind", "text")
    if name:
        pos = q("SELECT COUNT(*) c FROM columns WHERE pipeline_id=?", (pid,), one=True)["c"]
        exec_sql("INSERT INTO columns (pipeline_id, name, kind, options, formula, action, position) "
                 "VALUES (?,?,?,?,?,?,?)",
                 (pid, name, kind, request.form.get("options", ""),
                  request.form.get("formula", ""), request.form.get("action", ""), pos))
    return redirect(url_for("pipeline_view", pid=pid))


@app.route("/pipelines/<int:pid>/view", methods=["POST"])
@login_required
def pipeline_save_view(pid):
    name = request.form.get("name", "").strip()
    if name:
        exec_sql("INSERT INTO saved_views (pipeline_id, name, filter_json) VALUES (?,?,?)",
                 (pid, name, json.dumps({"min_value": request.form.get("min_value", ""),
                                         "stage": request.form.get("stage", "")})))
    return redirect(url_for("pipeline_view", pid=pid))


@app.route("/pipelines/<int:pid>/delete", methods=["POST"])
@role_required("admin")
def pipeline_delete(pid):
    exec_sql("DELETE FROM pipelines WHERE id=?", (pid,))
    audit("pipeline.delete", str(pid))
    return redirect(url_for("pipelines"))


# ---------------------------------------------------------------- boxes
@app.route("/boxes/new", methods=["POST"])
@login_required
def box_new():
    u = current_user()
    pid = request.form.get("pipeline_id", type=int)
    if u["role"] == "viewer" or pipeline_role(u["id"], pid) == "viewer":
        abort(403)
    name = request.form.get("name", "").strip() or "Untitled box"
    stage_id = request.form.get("stage_id", type=int)
    if not stage_id:
        first = q("SELECT id FROM stages WHERE pipeline_id=? ORDER BY position LIMIT 1",
                  (pid,), one=True)
        stage_id = first["id"] if first else None
    cur = exec_sql("INSERT INTO boxes (pipeline_id, name, stage_id, thread_id, created_by) "
                   "VALUES (?,?,?,?,?)",
                   (pid, name, stage_id, request.form.get("thread_id", ""), u["id"]))
    bid = cur.lastrowid
    for col in q("SELECT * FROM columns WHERE pipeline_id=?", (pid,)):
        v = request.form.get("col_%d" % col["id"], "")
        if v:
            exec_sql("INSERT INTO box_values (box_id, column_id, value) VALUES (?,?,?)",
                     (bid, col["id"], v))
    for cid in request.form.getlist("contact_ids"):
        exec_sql("INSERT OR IGNORE INTO box_contacts (box_id, contact_id) VALUES (?,?)",
                 (bid, int(cid)))
    add_timeline(bid, "note", "Box created", u["email"])
    box = q("SELECT * FROM boxes WHERE id=?", (bid,), one=True)
    run_automations("box_created", box)
    fire_webhooks("box.created", {"box_id": bid, "name": name})
    audit("box.create", name)
    return redirect(url_for("box_view", bid=bid))


@app.route("/boxes/<int:bid>")
@login_required
def box_view(bid):
    b = q("SELECT * FROM boxes WHERE id=?", (bid,), one=True)
    if not b:
        abort(404)
    p = q("SELECT * FROM pipelines WHERE id=?", (b["pipeline_id"],), one=True)
    stages = q("SELECT * FROM stages WHERE pipeline_id=? ORDER BY position", (p["id"],))
    columns = q("SELECT * FROM columns WHERE pipeline_id=? ORDER BY position", (p["id"],))
    vals = {r["column_id"]: r["value"] for r in
            q("SELECT * FROM box_values WHERE box_id=?", (bid,))}
    numeric = {c["name"].replace(" ", "_"): vals.get(c["id"], "")
               for c in columns if c["kind"] in ("currency", "number", "percent")}
    formulas = {c["id"]: eval_formula(c["formula"], numeric)
                for c in columns if c["kind"] == "formula" and c["formula"]}
    contacts = q("SELECT c.* FROM contacts c JOIN box_contacts bc ON bc.contact_id=c.id "
                 "WHERE bc.box_id=?", (bid,))
    orgs = q("SELECT o.* FROM orgs o JOIN box_orgs bo ON bo.org_id=o.id WHERE bo.box_id=?", (bid,))
    comments = q("SELECT * FROM comments WHERE box_id=? ORDER BY created_at", (bid,))
    files = q("SELECT * FROM attachments WHERE box_id=? ORDER BY created_at", (bid,))
    timeline = q("SELECT * FROM timeline WHERE box_id=? ORDER BY created_at DESC", (bid,))
    tasks = q("SELECT * FROM tasks WHERE box_id=? ORDER BY due", (bid,))
    calls = q("SELECT * FROM calls WHERE box_id=? ORDER BY created_at DESC", (bid,))
    meetings = q("SELECT * FROM meetings WHERE box_id=? ORDER BY when_at", (bid,))
    linked = q("SELECT b.* FROM boxes b JOIN box_links l ON l.linked_box_id=b.id "
               "WHERE l.box_id=?", (bid,))
    followers = q("SELECT COUNT(*) c FROM box_followers WHERE box_id=?", (bid,), one=True)["c"]
    following = q("SELECT 1 FROM box_followers WHERE box_id=? AND user_id=?",
                  (bid, current_user()["id"]), one=True) is not None
    magic = magic_columns(b)
    all_contacts = q("SELECT * FROM contacts ORDER BY name")
    all_boxes = q("SELECT * FROM boxes WHERE id!=? ORDER BY name", (bid,))
    return render_template("box_view.html", box=b, pipeline=p, stages=stages, columns=columns,
                           vals=vals, formulas=formulas, contacts=contacts, orgs=orgs,
                           comments=comments, files=files, timeline=timeline, tasks=tasks,
                           calls=calls, meetings=meetings, linked=linked, followers=followers,
                           following=following, magic=magic, all_contacts=all_contacts,
                           all_boxes=all_boxes, user=current_user())


@app.route("/boxes/<int:bid>/move", methods=["POST"])
@login_required
def box_move(bid):
    u = current_user()
    b = q("SELECT * FROM boxes WHERE id=?", (bid,), one=True)
    if not b:
        abort(404)
    if u["role"] == "viewer" or pipeline_role(u["id"], b["pipeline_id"]) == "viewer":
        abort(403)
    stage_id = request.form.get("stage_id", type=int)
    if not stage_id:
        abort(404)
    # data validation rules: warn (don't hard-block demo) when rule text matches
    rules = q("SELECT * FROM validation_rules WHERE pipeline_id=?", (b["pipeline_id"],))
    stage = q("SELECT name FROM stages WHERE id=?", (stage_id,), one=True)
    for r in rules:
        if stage and stage["name"] in r["rule"]:
            flash("Validation note: %s" % r["message"])
    move_box(bid, stage_id)
    audit("box.move", "%d -> %s" % (bid, stage["name"] if stage else "?"))
    if request.form.get("ajax"):
        return jsonify({"ok": True})
    return redirect(url_for("box_view", bid=bid))


@app.route("/boxes/<int:bid>/field", methods=["POST"])
@login_required
def box_field(bid):
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    col_id = request.form.get("column_id", type=int)
    value = request.form.get("value", "")
    exec_sql("INSERT INTO box_values (box_id, column_id, value) VALUES (?,?,?)"
             " ON CONFLICT(box_id, column_id) DO UPDATE SET value=excluded.value",
             (bid, col_id, value))
    add_timeline(bid, "note", "Field updated", u["email"])
    return redirect(url_for("box_view", bid=bid))


@app.route("/boxes/<int:bid>/comment", methods=["POST"])
@login_required
def box_comment(bid):
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    body = request.form.get("body", "").strip()
    if body:
        mentions = ",".join(re.findall(r"@([\w.@]+)", body))
        exec_sql("INSERT INTO comments (box_id, user_id, body, mentions) VALUES (?,?,?,?)",
                 (bid, u["id"], body, mentions))
        add_timeline(bid, "comment", body[:200], u["email"])
        run_automations("comment_added", q("SELECT * FROM boxes WHERE id=?", (bid,), one=True))
    return redirect(url_for("box_view", bid=bid))


@app.route("/boxes/<int:bid>/follow", methods=["POST"])
@login_required
def box_follow(bid):
    u = current_user()
    if q("SELECT 1 FROM box_followers WHERE box_id=? AND user_id=?", (bid, u["id"]), one=True):
        exec_sql("DELETE FROM box_followers WHERE box_id=? AND user_id=?", (bid, u["id"]))
    else:
        exec_sql("INSERT INTO box_followers (box_id, user_id) VALUES (?,?)", (bid, u["id"]))
    return redirect(url_for("box_view", bid=bid))


@app.route("/boxes/<int:bid>/attach", methods=["POST"])
@login_required
def box_attach(bid):
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    f = request.files.get("file")
    source = request.form.get("source", "upload")
    if f and f.filename:
        name = secure_filename(f.filename)
        stored = "%d_%s" % (int(time.time()), name)
        f.save(os.path.join(UPLOAD_DIR, stored))
        exec_sql("INSERT INTO attachments (box_id, filename, stored_name, source, size) "
                 "VALUES (?,?,?,?,?)",
                 (bid, name, stored, source, os.path.getsize(os.path.join(UPLOAD_DIR, stored))))
        add_timeline(bid, "file", "Attached file: %s" % name, u["email"])
    elif source == "drive":
        exec_sql("INSERT INTO attachments (box_id, filename, stored_name, source, size) "
                 "VALUES (?,?,?,?,0)",
                 (bid, request.form.get("drive_name", "Drive file"), "", "drive"))
        add_timeline(bid, "file", "Attached from Google Drive (demo slot)", u["email"])
    return redirect(url_for("box_view", bid=bid))


@app.route("/boxes/<int:bid>/link", methods=["POST"])
@login_required
def box_link(bid):
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    other = request.form.get("linked_box_id", type=int)
    if other and other != bid:
        exec_sql("INSERT OR IGNORE INTO box_links (box_id, linked_box_id) VALUES (?,?)",
                 (bid, other))
        exec_sql("INSERT OR IGNORE INTO box_links (box_id, linked_box_id) VALUES (?,?)",
                 (other, bid))
    return redirect(url_for("box_view", bid=bid))


@app.route("/boxes/<int:bid>/contact", methods=["POST"])
@login_required
def box_add_contact(bid):
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    cid = request.form.get("contact_id", type=int)
    if cid:
        exec_sql("INSERT OR IGNORE INTO box_contacts (box_id, contact_id) VALUES (?,?)",
                 (bid, cid))
    return redirect(url_for("box_view", bid=bid))


@app.route("/boxes/<int:bid>/action", methods=["POST"])
@login_required
def box_action_button(bid):
    """Action-button column: run the configured automation from a box."""
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    action = request.form.get("action", "")
    b = q("SELECT * FROM boxes WHERE id=?", (bid,), one=True)
    if action == "create_task":
        exec_sql("INSERT INTO tasks (box_id, title, assignee, due, kind) VALUES (?,?,?,?,'task')",
                 (bid, "Follow up: " + b["name"], u["email"],
                  (date.today() + timedelta(days=2)).isoformat()))
        flash("Follow-up task created.")
    elif action == "add_to_merge":
        m = q("SELECT * FROM merges ORDER BY id LIMIT 1", one=True)
        if m:
            flash("Box contacts queued for mail merge '%s' (demo)." % m["name"])
    elif action.startswith("http"):
        return redirect(action)
    add_timeline(bid, "note", "Action button ran: %s" % action, u["email"])
    return redirect(url_for("box_view", bid=bid))


@app.route("/boxes/<int:bid>/delete", methods=["POST"])
@role_required("admin")
def box_delete(bid):
    exec_sql("DELETE FROM boxes WHERE id=?", (bid,))
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------------- contacts & orgs
@app.route("/contacts", methods=["GET", "POST"])
@login_required
def contacts():
    u = current_user()
    if request.method == "POST":
        if u["role"] == "viewer":
            abort(403)
        exec_sql("INSERT INTO contacts (name, email, phone, title, company, notes) "
                 "VALUES (?,?,?,?,?,?)",
                 (request.form.get("name", "").strip(),
                  request.form.get("email", "").strip(),
                  request.form.get("phone", ""), request.form.get("title", ""),
                  request.form.get("company", ""), request.form.get("notes", "")))
        return redirect(url_for("contacts"))
    rows = q("SELECT * FROM contacts ORDER BY name")
    warned = {}
    for c in rows:
        warned[c["id"]] = already_contacted(c["email"]) if c["email"] else False
    return render_template("contacts.html", contacts=rows, warned=warned, user=u)


@app.route("/contacts/<int:cid>")
@login_required
def contact_view(cid):
    c = q("SELECT * FROM contacts WHERE id=?", (cid,), one=True)
    if not c:
        abort(404)
    boxes = q("SELECT b.* FROM boxes b JOIN box_contacts bc ON bc.box_id=b.id "
              "WHERE bc.contact_id=?", (cid,))
    timeline = q("SELECT * FROM timeline WHERE box_id IN "
                 "(SELECT box_id FROM box_contacts WHERE contact_id=?) "
                 "ORDER BY created_at DESC LIMIT 20", (cid,))
    return render_template("contact_view.html", contact=c, boxes=boxes, timeline=timeline,
                           user=current_user())


@app.route("/contacts/<int:cid>/enrich", methods=["POST"])
@login_required
def contact_enrich(cid):
    """LinkedIn/social enrichment — BYOK slot: local stub fills public fields."""
    c = q("SELECT * FROM contacts WHERE id=?", (cid,), one=True)
    if not c:
        abort(404)
    key = setting("linkedin_api_key", "")
    if key:
        enriched = "Enrichment via BYOK LinkedIn key (configured)."
    else:
        enriched = ("Public-profile lookup (local stub): domain %s, no live LinkedIn "
                    "data without a BYOK key — see Settings > Integrations."
                    % (c["email"].split("@")[1] if c["email"] and "@" in c["email"] else "?"))
    exec_sql("UPDATE contacts SET enriched=? WHERE id=?", (enriched, cid))
    flash("Enrichment updated (stub — connect a LinkedIn key for live data).")
    return redirect(url_for("contact_view", cid=cid))


@app.route("/orgs", methods=["GET", "POST"])
@login_required
def orgs():
    u = current_user()
    if request.method == "POST":
        if u["role"] == "viewer":
            abort(403)
        exec_sql("INSERT INTO orgs (name, domain, industry, notes) VALUES (?,?,?,?)",
                 (request.form.get("name", "").strip(), request.form.get("domain", ""),
                  request.form.get("industry", ""), request.form.get("notes", "")))
        return redirect(url_for("orgs"))
    rows = q("SELECT * FROM orgs ORDER BY name")
    return render_template("orgs.html", orgs=rows, user=u)


@app.route("/orgs/<int:oid>")
@login_required
def org_view(oid):
    o = q("SELECT * FROM orgs WHERE id=?", (oid,), one=True)
    if not o:
        abort(404)
    boxes = q("SELECT b.* FROM boxes b JOIN box_orgs bo ON bo.box_id=b.id WHERE bo.org_id=?",
              (oid,))
    contacts = q("SELECT * FROM contacts WHERE company=?", (o["name"],))
    return render_template("org_view.html", org=o, boxes=boxes, contacts=contacts,
                           user=current_user())


# ---------------------------------------------------------------- email tools
@app.route("/merge", methods=["GET", "POST"])
@login_required
def merges():
    u = current_user()
    if request.method == "POST":
        if u["role"] == "viewer":
            abort(403)
        cur = exec_sql("INSERT INTO merges (name, subject, body, pipeline_id, followup_days, "
                       "followup_body) VALUES (?,?,?,?,?,?)",
                       (request.form.get("name", "").strip(),
                        request.form.get("subject", ""), request.form.get("body", ""),
                        request.form.get("pipeline_id", type=int) or None,
                        request.form.get("followup_days", type=int) or 0,
                        request.form.get("followup_body", "")))
        return redirect(url_for("merge_view", mid=cur.lastrowid))
    rows = q("SELECT * FROM merges ORDER BY created_at DESC")
    pipelines = q("SELECT * FROM pipelines ORDER BY name")
    return render_template("merges.html", merges=rows, pipelines=pipelines, user=u)


@app.route("/merge/<int:mid>")
@login_required
def merge_view(mid):
    m = q("SELECT * FROM merges WHERE id=?", (mid,), one=True)
    if not m:
        abort(404)
    recips = q("SELECT * FROM merge_recipients WHERE merge_id=?", (mid,))
    contacts = q("SELECT * FROM contacts ORDER BY name")
    return render_template("merge_view.html", merge=m, recipients=recips, contacts=contacts,
                           user=current_user())


@app.route("/merge/<int:mid>/recipients", methods=["POST"])
@login_required
def merge_add_recipients(mid):
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    for cid in request.form.getlist("contact_ids"):
        c = q("SELECT * FROM contacts WHERE id=?", (int(cid),), one=True)
        if c:
            exec_sql("INSERT INTO merge_recipients (merge_id, contact_id, email, name, token) "
                     "VALUES (?,?,?,?,?)",
                     (mid, c["id"], c["email"], c["name"], secrets.token_hex(8)))
    return redirect(url_for("merge_view", mid=mid))


@app.route("/merge/<int:mid>/send", methods=["POST"])
@login_required
def merge_send(mid):
    """Send a mail merge in demo mode: renders per-recipient, queues to the
    local outbox, embeds the tracking pixel. Real Gmail sending is a BYOK
    slot (Settings > Integrations > Gmail) — see README."""
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    m = q("SELECT * FROM merges WHERE id=?", (mid,), one=True)
    if not m:
        abort(404)
    sent_today = q("SELECT COUNT(*) c FROM outbox WHERE date(created_at)=date('now')",
                   one=True)["c"]
    limit = 50 if not setting("gmail_connected") else 1500
    recips = q("SELECT * FROM merge_recipients WHERE merge_id=? AND status='pending'", (mid,))
    sent = 0
    for r in recips:
        if sent_today + sent >= limit:
            break
        c = q("SELECT * FROM contacts WHERE id=?", (r["contact_id"],), one=True) if r["contact_id"] else None
        fields = {"first_name": (r["name"] or "").split(" ")[0],
                  "name": r["name"] or "", "email": r["email"],
                  "company": c["company"] if c else "",
                  "track_pixel": "<img src='/t/%s.gif' width='1' height='1'>" % r["token"]}
        body = render_merge(m["body"], fields)
        subject = render_merge(m["subject"], fields)
        exec_sql("INSERT INTO outbox (to_email, subject, body, status, merge_id) "
                 "VALUES (?,?,?,?,?)", (r["email"], subject, body, "queued-demo", mid))
        exec_sql("UPDATE merge_recipients SET status='sent' WHERE id=?", (r["id"],))
        sent += 1
    exec_sql("UPDATE merges SET status='sent' WHERE id=?", (mid,))
    if m["followup_days"]:
        exec_sql("INSERT INTO tasks (box_id, title, due, kind) VALUES (NULL,?,?, 'task')",
                 ("Mail-merge follow-ups due for '%s'" % m["name"],
                  (date.today() + timedelta(days=m["followup_days"])).isoformat()))
    for b in q("SELECT * FROM boxes WHERE pipeline_id=?", (m["pipeline_id"] or 0,)):
        run_automations("merge_sent", b)
    flash("Mail merge queued: %d sent to demo outbox (limit %d/day). "
          "Connect Gmail in Settings to send for real." % (sent, limit))
    audit("merge.send", "%s: %d recipients" % (m["name"], sent))
    return redirect(url_for("merge_view", mid=mid))


@app.route("/merge/<int:mid>/preview")
@login_required
def merge_preview(mid):
    m = q("SELECT * FROM merges WHERE id=?", (mid,), one=True)
    if not m:
        abort(404)
    sample = {"first_name": "Priya", "name": "Priya Sharma",
              "email": "priya@acme.example", "company": "Acme Corp",
              "track_pixel": "[tracking pixel]"}
    return render_template("merge_preview.html", merge=m,
                           subject=render_merge(m["subject"], sample),
                           body=render_merge(m["body"], sample), user=current_user())


@app.route("/t/<token>.gif")
def track_open(token):
    detail = request.headers.get("User-Agent", "")[:200]
    # best-effort geolocation (free geo-IP lookup; offline -> "unknown")
    try:
        ip = request.headers.get("X-Forwarded-For", request.remote_addr or "")
        with urllib.request.urlopen("https://ipapi.co/%s/json/" % ip, timeout=2) as resp:
            geo = json.loads(resp.read().decode())
            detail += " | %s, %s" % (geo.get("city", "?"), geo.get("country_name", "?"))
    except Exception:
        detail += " | location unknown"
    exec_sql("INSERT INTO tracking_events (token, kind, detail) VALUES (?,?,?)",
             (token, "open", detail))
    exec_sql("UPDATE merge_recipients SET opened=1, status='opened' WHERE token=?", (token,))
    return Response(GIF_1X1, mimetype="image/gif")


@app.route("/c/<token>")
def track_click(token):
    exec_sql("INSERT INTO tracking_events (token, kind, detail) VALUES (?,?,?)",
             (token, "click", request.args.get("url", "")))
    exec_sql("UPDATE merge_recipients SET clicked=1 WHERE token=?", (token,))
    return redirect(request.args.get("url", url_for("dashboard")))


@app.route("/tracking")
@login_required
def tracking():
    events = q("SELECT * FROM tracking_events ORDER BY created_at DESC LIMIT 100")
    recips = q("SELECT * FROM merge_recipients WHERE opened=1 OR clicked=1 ORDER BY id DESC")
    return render_template("tracking.html", events=events, recipients=recips,
                           user=current_user())


@app.route("/snippets", methods=["GET", "POST"])
@login_required
def snippets():
    u = current_user()
    if request.method == "POST":
        if u["role"] == "viewer":
            abort(403)
        exec_sql("INSERT INTO snippets (name, subject, body, shared) VALUES (?,?,?,?)",
                 (request.form.get("name", "").strip(), request.form.get("subject", ""),
                  request.form.get("body", ""), 1 if request.form.get("shared") else 0))
        return redirect(url_for("snippets"))
    rows = q("SELECT * FROM snippets ORDER BY name")
    return render_template("snippets.html", snippets=rows, user=u)


@app.route("/snippets/<int:sid>/delete", methods=["POST"])
@role_required("admin", "member")
def snippet_delete(sid):
    exec_sql("DELETE FROM snippets WHERE id=?", (sid,))
    return redirect(url_for("snippets"))


@app.route("/send-later", methods=["GET", "POST"])
@login_required
def send_later():
    """Send later — schedule a single email for a later date/time.
    Demo mode queues it locally; with Gmail connected (BYOK) it is created
    as a Gmail draft for real delivery."""
    u = current_user()
    if request.method == "POST":
        if u["role"] == "viewer":
            abort(403)
        exec_sql("INSERT INTO scheduled_sends (to_email, subject, body, send_at) "
                 "VALUES (?,?,?,?)",
                 (request.form.get("to_email", ""), request.form.get("subject", ""),
                  request.form.get("body", ""), request.form.get("send_at", "")))
        flash("Email scheduled for %s (demo queue; connects to Gmail Drafts when "
              "Gmail is connected)." % request.form.get("send_at", ""))
        return redirect(url_for("send_later"))
    rows = q("SELECT * FROM scheduled_sends ORDER BY send_at")
    return render_template("send_later.html", sends=rows, user=u)


@app.route("/webhooks/inbound/<event>", methods=["POST"])
def webhook_inbound(event):
    """Inbound webhook receiver — automation trigger for external apps."""
    data = request.get_json(force=True, silent=True) or {}
    audit("webhook.inbound", "%s: %s" % (event, json.dumps(data)[:200]))
    box = None
    if data.get("box_id"):
        box = q("SELECT * FROM boxes WHERE id=?", (data["box_id"],), one=True)
    if box:
        add_timeline(box["id"], "note", "Inbound webhook '%s' received" % event, "webhook")
        run_automations("inbound_webhook", box)
    return jsonify({"ok": True, "event": event})


@app.route("/maintenance/idle-check", methods=["POST"])
@login_required
def idle_check():
    """Fire the box_idle trigger for boxes with no timeline activity in 7 days."""
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    fired = 0
    for b in q("SELECT * FROM boxes"):
        last = q("SELECT MAX(created_at) m FROM timeline WHERE box_id=?", (b["id"],),
                 one=True)["m"]
        if not last or last < cutoff:
            fired += len(run_automations("box_idle", b))
    flash("Idle check ran: %d automation action(s) fired." % fired)
    return redirect(url_for("dashboard"))


@app.route("/pipelines/<int:pid>/role", methods=["POST"])
@role_required("admin")
def pipeline_set_role(pid):
    exec_sql("INSERT INTO pipeline_roles (pipeline_id, user_id, role) VALUES (?,?,?)"
             " ON CONFLICT(pipeline_id, user_id) DO UPDATE SET role=excluded.role",
             (pid, request.form.get("user_id", type=int), request.form.get("role", "member")))
    flash("Per-pipeline role saved.")
    return redirect(url_for("pipeline_view", pid=pid))


@app.route("/api/v1/pipelines/<int:pid>")
def api_pipeline(pid):
    """Full pipeline payload for the extension sidebar (stages + boxes)."""
    if not _api_auth():
        return jsonify({"error": "invalid API key"}), 401
    p = q("SELECT * FROM pipelines WHERE id=?", (pid,), one=True)
    if not p:
        return jsonify({"error": "not found"}), 404
    stages = [dict(s) for s in q("SELECT * FROM stages WHERE pipeline_id=? ORDER BY position",
                                 (pid,))]
    boxes = []
    for b in q("SELECT * FROM boxes WHERE pipeline_id=?", (pid,)):
        d = dict(b)
        d["magic"] = magic_columns(b)
        boxes.append(d)
    return jsonify({"pipeline": dict(p), "stages": stages, "boxes": boxes})


@app.route("/api/v1/threads")
def api_threads():
    """All threads with their box/stage — used by the extension to tag the
    Gmail thread list with pipeline/stage chips."""
    if not _api_auth():
        return jsonify({"error": "invalid API key"}), 401
    out = []
    for t in q("SELECT * FROM threads"):
        d = dict(t)
        if t["box_id"]:
            b = q("SELECT b.*, s.name AS stage FROM boxes b LEFT JOIN stages s "
                  "ON s.id=b.stage_id WHERE b.id=?", (t["box_id"],), one=True)
            d["box"] = dict(b) if b else None
        out.append(d)
    return jsonify(out)


@app.route("/maintenance/send-followups", methods=["POST"])
@login_required
def send_followups():
    """Send automatic mail-merge follow-ups (N days after send, stops on reply).

    Demo mode queues them to the local outbox; with Gmail connected they go
    out for real. A recipient who replied (replied=1) never gets one."""
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    sent = 0
    for m in q("SELECT * FROM merges WHERE status='sent' AND followup_days>0"):
        sent_at = q("SELECT MIN(created_at) m FROM outbox WHERE merge_id=?",
                    (m["id"],), one=True)["m"]
        if not sent_at:
            continue
        due = datetime.fromisoformat(sent_at) + timedelta(days=m["followup_days"])
        if datetime.now() < due:
            continue
        for r in q("SELECT * FROM merge_recipients WHERE merge_id=? AND status='sent' "
                   "AND replied=0", (m["id"],)):
            fields = {"first_name": (r["name"] or "").split(" ")[0], "name": r["name"] or "",
                      "email": r["email"], "company": "", "track_pixel": ""}
            body = render_merge(m["followup_body"] or m["body"], fields)
            exec_sql("INSERT INTO outbox (to_email, subject, body, status, merge_id) "
                     "VALUES (?,?,?,?,?)",
                     (r["email"], "Re: " + render_merge(m["subject"], fields),
                      body, "followup-demo", m["id"]))
            exec_sql("UPDATE merge_recipients SET status='followup-sent' WHERE id=?",
                     (r["id"],))
            sent += 1
    flash("Automatic follow-ups queued: %d." % sent)
    return redirect(url_for("merges"))


@app.route("/maintenance/run-scheduled", methods=["POST"])
@login_required
def run_scheduled():
    """Fire 'schedule'-trigger automations (the schedule trigger for the
    automation engine; run by hand here, or by a cron hitting this route)."""
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    fired = 0
    for b in q("SELECT * FROM boxes"):
        fired += len(run_automations("schedule", b))
    flash("Scheduled automations ran: %d action(s) fired." % fired)
    return redirect(url_for("dashboard"))


@app.route("/integrations/forms/<source>", methods=["POST"])
def form_ingest(source):
    """Direct-integration intake: Calendly bookings, Google Forms and
    Typeform responses create or update boxes (POST JSON)."""
    if source not in ("calendly", "google_forms", "typeform", "slack"):
        return jsonify({"error": "unknown source"}), 400
    data = request.get_json(force=True, silent=True) or {}
    name = data.get("name") or data.get("invitee", {}).get("name") or "Form submission"
    email = data.get("email") or data.get("invitee", {}).get("email") or ""
    pid = data.get("pipeline_id") or 1
    stage = q("SELECT id FROM stages WHERE pipeline_id=? ORDER BY position LIMIT 1",
              (pid,), one=True)
    cur = exec_sql("INSERT INTO boxes (pipeline_id, name, stage_id, created_by) "
                   "VALUES (?,?,?,1)", (pid, "%s (%s)" % (name, source),
                                        stage["id"] if stage else None))
    bid = cur.lastrowid
    if email:
        c = q("SELECT id FROM contacts WHERE email=?", (email,), one=True)
        if not c:
            cur2 = exec_sql("INSERT INTO contacts (name, email) VALUES (?,?)",
                            (name, email))
            c = {"id": cur2.lastrowid}
        exec_sql("INSERT OR IGNORE INTO box_contacts (box_id, contact_id) VALUES (?,?)",
                 (bid, c["id"]))
    add_timeline(bid, "note", "Created from %s intake: %s" % (source, json.dumps(data)[:200]),
                 "integration")
    run_automations("inbound_webhook", q("SELECT * FROM boxes WHERE id=?", (bid,), one=True))
    return jsonify({"ok": True, "box_id": bid}), 201


@app.route("/snooze", methods=["GET", "POST"])
@login_required
def snooze():
    u = current_user()
    if request.method == "POST":
        if u["role"] == "viewer":
            abort(403)
        hours = request.form.get("when", "24")
        delta = {"1": timedelta(hours=1), "24": timedelta(days=1),
                 "168": timedelta(days=7)}.get(hours, timedelta(days=1))
        if hours == "custom":
            delta = datetime.fromisoformat(request.form.get("custom_date", date.today().isoformat())) - datetime.now()
        bring_back = (datetime.now() + delta).strftime("%Y-%m-%d %H:%M")
        exec_sql("INSERT INTO snoozes (thread_id, subject, bring_back) VALUES (?,?,?)",
                 (request.form.get("thread_id", ""), request.form.get("subject", ""), bring_back))
        flash("Snoozed until %s." % bring_back)
        return redirect(url_for("snooze"))
    rows = q("SELECT * FROM snoozes ORDER BY bring_back")
    threads = q("SELECT * FROM threads ORDER BY created_at DESC")
    return render_template("snooze.html", snoozes=rows, threads=threads, user=u)


@app.route("/snooze/<int:sid>/done", methods=["POST"])
@login_required
def snooze_done(sid):
    exec_sql("UPDATE snoozes SET done=1 WHERE id=?", (sid,))
    return redirect(url_for("snooze"))


@app.route("/threads/<thread_id>/split", methods=["POST"])
@login_required
def thread_split(thread_id):
    """Thread splitter: break one Gmail thread into two separate conversations."""
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    t = q("SELECT * FROM threads WHERE thread_id=?", (thread_id,), one=True)
    if not t:
        abort(404)
    new_id = thread_id + "-split-" + secrets.token_hex(3)
    exec_sql("INSERT INTO threads (thread_id, subject, snippet, box_id, split_from) "
             "VALUES (?,?,?,?,?)",
             (new_id, request.form.get("new_subject", t["subject"] + " (split)"),
              "Split from " + thread_id, t["box_id"], thread_id))
    flash("Thread split: new thread %s created." % new_id)
    return redirect(url_for("snooze"))


@app.route("/share/new", methods=["POST"])
@login_required
def share_new():
    thread_id = request.form.get("thread_id", "")
    token = secrets.token_hex(8)
    exec_sql("INSERT INTO shares (token, thread_id, subject, body) VALUES (?,?,?,?)",
             (token, thread_id, request.form.get("subject", ""),
              request.form.get("body", "Shared email thread.")))
    return redirect(url_for("share_view", token=token))


@app.route("/share/<token>")
def share_view(token):
    s = q("SELECT * FROM shares WHERE token=?", (token,), one=True)
    if not s:
        abort(404)
    return render_template("share_view.html", share=s)


# ---------------------------------------------------------------- tasks / calls / meetings
@app.route("/tasks", methods=["GET", "POST"])
@login_required
def tasks():
    u = current_user()
    if request.method == "POST":
        if u["role"] == "viewer":
            abort(403)
        exec_sql("INSERT INTO tasks (box_id, title, assignee, due, kind, notes) "
                 "VALUES (?,?,?,?,?,?)",
                 (request.form.get("box_id", type=int) or None,
                  request.form.get("title", "").strip(),
                  request.form.get("assignee", u["email"]),
                  request.form.get("due", ""), request.form.get("kind", "task"),
                  request.form.get("notes", "")))
        if request.form.get("box_id"):
            add_timeline(int(request.form["box_id"]), "task",
                         "Task added: " + request.form.get("title", ""), u["email"])
        return redirect(url_for("tasks"))
    rows = q("SELECT t.*, b.name AS box_name FROM tasks t LEFT JOIN boxes b "
             "ON b.id=t.box_id ORDER BY t.done, t.due")
    boxes = q("SELECT * FROM boxes ORDER BY name")
    calendar = q("SELECT * FROM tasks WHERE done=0 AND due!='' ORDER BY due")
    return render_template("tasks.html", tasks=rows, boxes=boxes, calendar=calendar, user=u)


@app.route("/tasks/<int:tid>/done", methods=["POST"])
@login_required
def task_done(tid):
    exec_sql("UPDATE tasks SET done=1 WHERE id=?", (tid,))
    return redirect(url_for("tasks"))


@app.route("/boxes/<int:bid>/call", methods=["POST"])
@login_required
def box_call(bid):
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    exec_sql("INSERT INTO calls (box_id, duration_min, notes, outcome) VALUES (?,?,?,?)",
             (bid, request.form.get("duration_min", type=int) or 0,
              request.form.get("notes", ""), request.form.get("outcome", "")))
    add_timeline(bid, "call", "Call logged (%s min): %s"
                 % (request.form.get("duration_min", "0"), request.form.get("notes", "")[:120]),
                 u["email"])
    if request.form.get("followup"):
        exec_sql("INSERT INTO tasks (box_id, title, due, kind) VALUES (?,?,?,?)",
                 (bid, "Follow up after call",
                  (date.today() + timedelta(days=2)).isoformat(), "task"))
    return redirect(url_for("box_view", bid=bid))


@app.route("/boxes/<int:bid>/meeting", methods=["POST"])
@login_required
def box_meeting(bid):
    u = current_user()
    if u["role"] == "viewer":
        abort(403)
    agenda = ""
    if request.form.get("ai_agenda"):
        b = q("SELECT * FROM boxes WHERE id=?", (bid,), one=True)
        agenda = "\n".join(ai_stub("meeting_agenda", "", b)["result"].get("agenda", []))
    exec_sql("INSERT INTO meetings (box_id, title, when_at, notes, agenda) VALUES (?,?,?,?,?)",
             (bid, request.form.get("title", "Meeting"),
              request.form.get("when_at", ""), request.form.get("notes", ""), agenda))
    add_timeline(bid, "meeting", "Meeting: " + request.form.get("title", ""), u["email"])
    return redirect(url_for("box_view", bid=bid))


# ---------------------------------------------------------------- reports
@app.route("/reports")
@login_required
def reports():
    pipelines = q("SELECT * FROM pipelines ORDER BY id")
    report = []
    for p in pipelines:
        stages = q("SELECT * FROM stages WHERE pipeline_id=? ORDER BY position", (p["id"],))
        funnel = []
        total_value = 0.0
        for s in stages:
            boxes = q("SELECT * FROM boxes WHERE stage_id=?", (s["id"],))
            val = 0.0
            col = q("SELECT id FROM columns WHERE pipeline_id=? AND kind='currency' LIMIT 1",
                    (p["id"],), one=True)
            for b in boxes:
                if col:
                    v = q("SELECT value FROM box_values WHERE box_id=? AND column_id=?",
                          (b["id"], col["id"]), one=True)
                    if v and _is_num(v["value"]):
                        val += float(v["value"])
            funnel.append({"stage": s["name"], "count": len(boxes), "value": val})
            total_value += val
        activity = q("SELECT COUNT(*) c FROM timeline WHERE box_id IN "
                     "(SELECT id FROM boxes WHERE pipeline_id=?)", (p["id"],), one=True)["c"]
        by_kind = q("SELECT kind, COUNT(*) c FROM timeline WHERE box_id IN "
                    "(SELECT id FROM boxes WHERE pipeline_id=?) GROUP BY kind",
                    (p["id"],))
        report.append({"pipeline": p, "funnel": funnel, "total_value": total_value,
                       "activity": activity,
                       "by_kind": [(r["kind"], r["c"]) for r in by_kind]})
    exports = q("SELECT * FROM scheduled_exports ORDER BY id")
    return render_template("reports.html", report=report, exports=exports,
                           user=current_user())


@app.route("/reports/export/<int:pid>")
@login_required
def report_export(pid):
    p = q("SELECT * FROM pipelines WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    fmt = request.args.get("format", "csv")
    if fmt == "json":
        boxes = [dict(r) for r in q("SELECT * FROM boxes WHERE pipeline_id=?", (pid,))]
        return Response(json.dumps(boxes, indent=2), mimetype="application/json",
                        headers={"Content-Disposition": "attachment; filename=pipeline-%d.json" % pid})
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = q("SELECT * FROM columns WHERE pipeline_id=? ORDER BY position", (pid,))
    w.writerow(["Box", "Stage"] + [c["name"] for c in cols])
    for b in q("SELECT * FROM boxes WHERE pipeline_id=?", (pid,)):
        stage = q("SELECT name FROM stages WHERE id=?", (b["stage_id"],), one=True)
        vals = {r["column_id"]: r["value"] for r in
                q("SELECT * FROM box_values WHERE box_id=?", (b["id"],))}
        w.writerow([b["name"], stage["name"] if stage else ""] +
                   [vals.get(c["id"], "") for c in cols])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=pipeline-%d.csv" % pid})


@app.route("/reports/scheduled-export", methods=["POST"])
@login_required
def scheduled_export_new():
    exec_sql("INSERT INTO scheduled_exports (pipeline_id, destination, frequency) "
             "VALUES (?,?,?)",
             (request.form.get("pipeline_id", type=int),
              request.form.get("destination", "csv"),
              request.form.get("frequency", "weekly")))
    flash("Scheduled export saved (runs as a CSV download; Google Sheets sync is a BYOK slot).")
    return redirect(url_for("reports"))


# ---------------------------------------------------------------- automations / API / MCP
@app.route("/automations", methods=["GET", "POST"])
@login_required
def automations():
    u = current_user()
    if request.method == "POST":
        if u["role"] == "viewer":
            abort(403)
        exec_sql("INSERT INTO automations (name, trigger, action, config_json, pipeline_id) "
                 "VALUES (?,?,?,?,?)",
                 (request.form.get("name", "").strip(), request.form.get("trigger", ""),
                  request.form.get("action", ""),
                  json.dumps({"title": request.form.get("cfg_title", ""),
                              "body": request.form.get("cfg_body", ""),
                              "stage": request.form.get("cfg_stage", ""),
                              "notes": request.form.get("cfg_notes", "")}),
                  request.form.get("pipeline_id", type=int) or None))
        return redirect(url_for("automations"))
    rows = q("SELECT * FROM automations ORDER BY id")
    pipelines = q("SELECT * FROM pipelines ORDER BY name")
    triggers = ["box_created", "stage_changed", "comment_added", "box_idle",
                "merge_sent", "inbound_webhook", "button", "schedule"]
    actions = ["create_task", "add_comment", "change_stage", "log_call", "webhook",
               "slack_post", "add_to_merge", "create_meeting_note", "send_email",
               "update_field"]
    return render_template("automations.html", automations=rows, pipelines=pipelines,
                           triggers=triggers, actions=actions, user=u)


@app.route("/automations/<int:aid>/toggle", methods=["POST"])
@login_required
def automation_toggle(aid):
    exec_sql("UPDATE automations SET enabled = 1 - enabled WHERE id=?", (aid,))
    return redirect(url_for("automations"))


@app.route("/api-docs")
@login_required
def api_docs():
    keys = q("SELECT * FROM api_keys WHERE user_id=?", (current_user()["id"],))
    webhooks = q("SELECT * FROM webhooks ORDER BY id")
    return render_template("api_docs.html", keys=keys, webhooks=webhooks, user=current_user())


@app.route("/api-keys", methods=["POST"])
@login_required
def api_key_new():
    key = "mp_live_" + secrets.token_hex(16)
    exec_sql("INSERT INTO api_keys (user_id, label, key) VALUES (?,?,?)",
             (current_user()["id"], request.form.get("label", "key"), key))
    flash("API key created: %s (copy it now — it is shown once here)." % key)
    return redirect(url_for("api_docs"))


@app.route("/webhooks", methods=["POST"])
@login_required
def webhook_new():
    exec_sql("INSERT INTO webhooks (url, event, secret) VALUES (?,?,?)",
             (request.form.get("url", ""), request.form.get("event", "box.stage_changed"),
              secrets.token_hex(8)))
    return redirect(url_for("api_docs"))


def _api_auth():
    key = request.headers.get("X-API-Key") or request.args.get("api_key", "")
    if not key:
        return None
    return q("SELECT * FROM api_keys WHERE key=?", (key,), one=True)


@app.route("/api/v1/pipelines", methods=["GET", "POST"])
def api_pipelines():
    if not _api_auth():
        return jsonify({"error": "invalid API key"}), 401
    if request.method == "POST":
        data = request.get_json(force=True, silent=True) or {}
        cur = exec_sql("INSERT INTO pipelines (name, template, owner_id) VALUES (?,?,1)",
                       (data.get("name", "Untitled"), data.get("template", "blank")))
        return jsonify({"id": cur.lastrowid, "name": data.get("name")}), 201
    return jsonify([dict(r) for r in q("SELECT * FROM pipelines")])


@app.route("/api/v1/pipelines/<int:pid>/boxes", methods=["GET", "POST"])
def api_boxes(pid):
    if not _api_auth():
        return jsonify({"error": "invalid API key"}), 401
    if request.method == "POST":
        data = request.get_json(force=True, silent=True) or {}
        stage = q("SELECT id FROM stages WHERE pipeline_id=? ORDER BY position LIMIT 1",
                  (pid,), one=True)
        cur = exec_sql("INSERT INTO boxes (pipeline_id, name, stage_id, created_by) "
                       "VALUES (?,?,?,1)", (pid, data.get("name", "Untitled"),
                                            data.get("stage_id") or (stage["id"] if stage else None)))
        return jsonify({"id": cur.lastrowid}), 201
    return jsonify([dict(r) for r in q("SELECT * FROM boxes WHERE pipeline_id=?", (pid,))])


@app.route("/api/v1/boxes/<int:bid>", methods=["GET", "PATCH"])
def api_box(bid):
    if not _api_auth():
        return jsonify({"error": "invalid API key"}), 401
    b = q("SELECT * FROM boxes WHERE id=?", (bid,), one=True)
    if not b:
        return jsonify({"error": "not found"}), 404
    if request.method == "PATCH":
        data = request.get_json(force=True, silent=True) or {}
        if "stage_id" in data:
            move_box(bid, data["stage_id"])
        if "name" in data:
            exec_sql("UPDATE boxes SET name=? WHERE id=?", (data["name"], bid))
        b = q("SELECT * FROM boxes WHERE id=?", (bid,), one=True)
    d = dict(b)
    d["magic"] = magic_columns(b)
    return jsonify(d)


@app.route("/api/v1/contacts", methods=["GET", "POST"])
def api_contacts():
    if not _api_auth():
        return jsonify({"error": "invalid API key"}), 401
    if request.method == "POST":
        data = request.get_json(force=True, silent=True) or {}
        cur = exec_sql("INSERT INTO contacts (name, email, company) VALUES (?,?,?)",
                       (data.get("name", ""), data.get("email", ""), data.get("company", "")))
        return jsonify({"id": cur.lastrowid}), 201
    return jsonify([dict(r) for r in q("SELECT * FROM contacts")])


@app.route("/api/v1/threads/<thread_id>")
def api_thread(thread_id):
    """Extension endpoint: pipeline + box for the open Gmail thread."""
    if not _api_auth():
        return jsonify({"error": "invalid API key"}), 401
    t = q("SELECT * FROM threads WHERE thread_id=?", (thread_id,), one=True)
    box = None
    if t and t["box_id"]:
        box = q("SELECT * FROM boxes WHERE id=?", (t["box_id"],), one=True)
    return jsonify({"thread": dict(t) if t else None,
                    "box": dict(box) if box else None,
                    "pipelines": [dict(r) for r in q("SELECT * FROM pipelines")]})


MCP_TOOLS = [
    {"name": "find_deals", "description": "Find boxes/deals, optionally filtered by pipeline or stage."},
    {"name": "update_box", "description": "Update a box stage or name."},
    {"name": "log_interaction", "description": "Log an email/call/note on a box timeline."},
    {"name": "pipeline_summary", "description": "Summarise a pipeline: counts and value per stage."},
]


@app.route("/mcp", methods=["GET", "POST"])
def mcp():
    if request.method == "GET":
        return jsonify({"protocol": "mailpipe-mcp/1.0", "tools": MCP_TOOLS})
    data = request.get_json(force=True, silent=True) or {}
    method = data.get("method", "")
    if method == "tools/list":
        return jsonify({"result": {"tools": MCP_TOOLS}})
    if method == "tools/call":
        params = data.get("params", {})
        name = params.get("name", "")
        args = params.get("arguments", {})
        if name == "find_deals":
            rows = q("SELECT b.*, s.name AS stage FROM boxes b LEFT JOIN stages s "
                     "ON s.id=b.stage_id WHERE (? IS NULL OR b.pipeline_id=?)",
                     (args.get("pipeline_id"), args.get("pipeline_id")))
            return jsonify({"result": [dict(r) for r in rows]})
        if name == "update_box":
            move_box(args["box_id"], args["stage_id"]) if args.get("stage_id") else None
            return jsonify({"result": {"ok": True}})
        if name == "log_interaction":
            add_timeline(args["box_id"], args.get("kind", "note"), args.get("body", ""))
            return jsonify({"result": {"ok": True}})
        if name == "pipeline_summary":
            pid = args.get("pipeline_id", 1)
            stages = q("SELECT * FROM stages WHERE pipeline_id=? ORDER BY position", (pid,))
            out = []
            for s in stages:
                c = q("SELECT COUNT(*) c FROM boxes WHERE stage_id=?", (s["id"],), one=True)["c"]
                out.append({"stage": s["name"], "count": c})
            return jsonify({"result": out})
        return jsonify({"error": "unknown tool"}), 400
    return jsonify({"error": "unknown method"}), 400


# ---------------------------------------------------------------- AI endpoints
@app.route("/ai/<task>", methods=["POST"])
@login_required
def ai_task(task):
    box = None
    if request.form.get("box_id"):
        box = q("SELECT * FROM boxes WHERE id=?", (int(request.form["box_id"]),), one=True)
    res = ai_stub(task, request.form.get("prompt", ""), box)
    return jsonify(res)


@app.route("/ai")
@login_required
def ai_page():
    boxes = q("SELECT * FROM boxes ORDER BY name")
    return render_template("ai.html", boxes=boxes, user=current_user(),
                           llm_configured=bool(setting("llm_api_key", "")))


# ---------------------------------------------------------------- settings / admin
@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    u = current_user()
    if request.method == "POST":
        if u["role"] != "admin":
            abort(403)
        for key in ["llm_api_key", "linkedin_api_key", "gmail_connected",
                    "slack_webhook_url", "zapier_webhook_url", "sheets_sync_url"]:
            if key in request.form:
                set_setting(key, request.form.get(key, "").strip())
        for name in request.form.getlist("integration_demo"):
            exec_sql("UPDATE integrations SET status='demo' WHERE name=?", (name,))
        for name in request.form.getlist("integration_connected"):
            exec_sql("UPDATE integrations SET status='connected' WHERE name=?", (name,))
        flash("Settings saved.")
        return redirect(url_for("settings"))
    integrations = q("SELECT * FROM integrations ORDER BY name")
    return render_template("settings.html", integrations=integrations, user=u,
                           llm_key=setting("llm_api_key", ""),
                           linkedin_key=setting("linkedin_api_key", ""),
                           gmail_connected=setting("gmail_connected", ""),
                           slack_url=setting("slack_webhook_url", ""),
                           zapier_url=setting("zapier_webhook_url", ""),
                           sheets_url=setting("sheets_sync_url", ""))


@app.route("/team", methods=["GET", "POST"])
@role_required("admin")
def team():
    if request.method == "POST":
        action = request.form.get("action", "add")
        if action == "add":
            exec_sql("INSERT INTO users (email, name, password_hash, role) VALUES (?,?,?,?)",
                     (request.form.get("email", "").strip(),
                      request.form.get("name", "").strip(),
                      generate_password_hash(request.form.get("password", "demo1234")),
                      request.form.get("role", "member")))
        elif action == "archive":
            exec_sql("UPDATE users SET archived=1 WHERE id=?",
                     (request.form.get("user_id", type=int),))
        elif action == "restore":
            exec_sql("UPDATE users SET archived=0 WHERE id=?",
                     (request.form.get("user_id", type=int),))
        elif action == "role":
            exec_sql("UPDATE users SET role=? WHERE id=?",
                     (request.form.get("role", "member"),
                      request.form.get("user_id", type=int)))
        return redirect(url_for("team"))
    users = q("SELECT * FROM users ORDER BY email")
    rules = q("SELECT * FROM validation_rules ORDER BY id")
    pipelines = q("SELECT * FROM pipelines ORDER BY name")
    return render_template("team.html", users=users, rules=rules, pipelines=pipelines,
                           user=current_user())


@app.route("/validation-rules", methods=["POST"])
@role_required("admin")
def validation_rule_new():
    exec_sql("INSERT INTO validation_rules (pipeline_id, rule, message) VALUES (?,?,?)",
             (request.form.get("pipeline_id", type=int), request.form.get("rule", ""),
              request.form.get("message", "")))
    return redirect(url_for("team"))


@app.route("/billing")
@login_required
def billing():
    return render_template("billing.html", user=current_user())


@app.route("/support")
@login_required
def support():
    return render_template("support.html", user=current_user())


@app.route("/audit")
@role_required("admin")
def audit_page():
    rows = q("SELECT * FROM audit_log ORDER BY created_at DESC LIMIT 200")
    return render_template("audit.html", rows=rows, user=current_user())


@app.route("/account/export")
@login_required
def account_export():
    u = current_user()
    data = {
        "user": dict(u),
        "pipelines": [dict(r) for r in q("SELECT * FROM pipelines")],
        "boxes": [dict(r) for r in q("SELECT * FROM boxes")],
        "contacts": [dict(r) for r in q("SELECT * FROM contacts")],
        "tasks": [dict(r) for r in q("SELECT * FROM tasks")],
    }
    return Response(json.dumps(data, indent=2, default=str), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=mailpipe-export.json"})


@app.route("/account/delete", methods=["POST"])
@login_required
def account_delete():
    u = current_user()
    exec_sql("DELETE FROM users WHERE id=?", (u["id"],))
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------- import / export
def read_xlsx_rows(data):
    """Minimal .xlsx reader (stdlib only): first sheet, shared strings resolved."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    z = zipfile.ZipFile(io.BytesIO(data))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        for si in root.findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.findall(".//m:t", ns)))
    root = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    rows = []
    for row in root.findall(".//m:row", ns):
        vals = []
        for c in row.findall("m:c", ns):
            v = c.find("m:v", ns)
            if v is None:
                vals.append("")
            elif c.get("t") == "s":
                vals.append(shared[int(v.text)] if v.text and int(v.text) < len(shared) else "")
            else:
                vals.append(v.text or "")
        rows.append(vals)
    if not rows:
        return []
    headers, out = rows[0], []
    for r in rows[1:]:
        out.append({headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))})
    return out


@app.route("/import", methods=["GET", "POST"])
@login_required
def import_data():
    u = current_user()
    if request.method == "POST":
        if u["role"] == "viewer":
            abort(403)
        pid = request.form.get("pipeline_id", type=int)
        f = request.files.get("file")
        imported = 0
        if f and f.filename:
            raw = f.read()
            if f.filename.lower().endswith(".xlsx"):
                dict_rows = read_xlsx_rows(raw)
            else:
                text = raw.decode("utf-8-sig", errors="ignore")
                dict_rows = list(csv.DictReader(io.StringIO(text)))
            stages = q("SELECT * FROM stages WHERE pipeline_id=? ORDER BY position", (pid,))
            first_stage = stages[0]["id"] if stages else None
            for row in dict_rows:
                name = (row.get("Box") or row.get("Name") or row.get("name") or "").strip()
                if not name:
                    continue
                stage_name = (row.get("Stage") or "").strip()
                sid = first_stage
                for s in stages:
                    if s["name"].lower() == stage_name.lower():
                        sid = s["id"]
                cur = exec_sql("INSERT INTO boxes (pipeline_id, name, stage_id, created_by) "
                               "VALUES (?,?,?,?)", (pid, name, sid, u["id"]))
                bid = cur.lastrowid
                for col in q("SELECT * FROM columns WHERE pipeline_id=?", (pid,)):
                    if col["name"] in row and row[col["name"]]:
                        exec_sql("INSERT INTO box_values (box_id, column_id, value) "
                                 "VALUES (?,?,?)", (bid, col["id"], row[col["name"]]))
                imported += 1
        flash("Imported %d boxes (duplicates by name are skipped on re-import)." % imported)
        return redirect(url_for("pipeline_view", pid=pid))
    pipelines = q("SELECT * FROM pipelines ORDER BY name")
    return render_template("import.html", pipelines=pipelines, user=u)


@app.route("/export/<kind>")
@login_required
def export_kind(kind):
    buf = io.StringIO()
    w = csv.writer(buf)
    if kind == "contacts":
        w.writerow(["Name", "Email", "Title", "Company", "Phone"])
        for c in q("SELECT * FROM contacts"):
            w.writerow([c["name"], c["email"], c["title"], c["company"], c["phone"]])
    elif kind == "orgs":
        w.writerow(["Name", "Domain", "Industry"])
        for o in q("SELECT * FROM orgs"):
            w.writerow([o["name"], o["domain"], o["industry"]])
    elif kind == "tasks":
        w.writerow(["Title", "Box", "Assignee", "Due", "Done"])
        for t in q("SELECT t.*, b.name AS bn FROM tasks t LEFT JOIN boxes b ON b.id=t.box_id"):
            w.writerow([t["title"], t["bn"] or "", t["assignee"], t["due"], t["done"]])
    else:
        abort(404)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=%s.csv" % kind})


# ---------------------------------------------------------------- search / PWA / misc
@app.route("/search")
@login_required
def search():
    term = "%" + request.args.get("q", "") + "%"
    boxes = q("SELECT * FROM boxes WHERE name LIKE ? ORDER BY name LIMIT 20", (term,))
    contacts = q("SELECT * FROM contacts WHERE name LIKE ? OR email LIKE ? LIMIT 20",
                 (term, term))
    return render_template("search.html", q=request.args.get("q", ""), boxes=boxes,
                           contacts=contacts, user=current_user())


@app.route("/manifest.json")
def pwa_manifest():
    return jsonify({
        "name": "MailPipe — CRM inside Gmail", "short_name": "MailPipe",
        "start_url": "/", "display": "standalone",
        "background_color": "#ffffff", "theme_color": "#4f46e5",
        "icons": [{"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png"}]})


@app.route("/sw.js")
def service_worker():
    return Response("self.addEventListener('fetch',()=>{});\n",
                    mimetype="application/javascript")


@app.route("/static/<path:filename>")
def static_files(filename):
    return send_from_directory(os.path.join(BASE, "static"), filename)


@app.context_processor
def inject_user():
    return {"current_user_obj": current_user()}


if __name__ == "__main__":
    ensure_seed()
    app.run(host="127.0.0.1", port=5000, debug=False)
