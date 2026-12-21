# MailPipe — free CRM that lives inside Gmail

A free, open-source, clean-room alternative to **Streak** (streak.com) — the CRM
that runs inside Gmail. MailPipe gives you pipelines, boxes, mail merge with
tracking, tasks, reports, automations, an API and an MCP server — plus a
**Manifest V3 Chrome extension** that injects a CRM sidebar into Gmail.

Everything is **free by default**. The original charges $49–$159/user/month;
MailPipe charges $0, with no plans, no per-seat pricing and no trial countdown.

## Quick start

```bash
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000 and log in:

| User | Password | Role |
|---|---|---|
| `admin@mailpipe.local` | `demo1234` | admin |
| `teammate@mailpipe.local` | `demo1234` | member |
| `viewer@mailpipe.local` | `demo1234` | viewer (read-only) |

Demo data is seeded on first run: a **Sales Pipeline** with 8 boxes across
stages, a **Fundraising** pipeline, contacts, organisations, a mail-merge
template, a snippet, a scheduled task, a call log, a meeting, a report view
and an automation rule.

## Chrome extension (the Gmail-native part)

1. In MailPipe, go to **API** and create an API key.
2. Open `chrome://extensions`, enable **Developer mode**, **Load unpacked**,
   pick the `extension/` folder.
3. Click the MailPipe toolbar icon, paste the server URL
   (`http://127.0.0.1:5000`) and your API key, save.
4. Open Gmail — a MailPipe sidebar appears on every thread: the linked box,
   its stage, days in stage and activity, add-a-box, notes, and a link to open
   the box in MailPipe. See `extension/README.md`.

## Features

- **Pipelines & boxes** — custom stages, kanban + table views, saved views,
  filters, custom columns (text/currency/date/dropdown/tag/people), **magic
  columns** (last interaction, days in stage, freshness, activity/email/call
  counts, followers, comments, files, creator), **formula columns** (safe
  arithmetic, e.g. `Value * 0.1`), linked boxes, action-button columns,
  box timeline, comments with @-mentions, followers, file attachments
  (upload + Google Drive slot).
- **Contacts & organisations** — shared directories, contact pages with full
  email-history timeline, already-contacted warnings, enrichment slot.
- **Email tools** — mail merge with per-recipient `{{variables}}`, automatic
  follow-up reminders, open tracking (1×1 pixel), link click tracking,
  per-thread tracking activity, snippets, **send later** scheduling, snooze,
  thread splitter, Streak Share public links.
- **Tasks, calls, meetings** — follow-up tasks with assignees/due dates,
  calendar view, call logs with suggested follow-ups, meeting notes with
  AI-generated agendas (stub/BYOK).
- **Reports** — pipeline value, funnel per stage, activity totals, CSV/JSON
  export, scheduled exports.
- **Collaboration** — shared pipelines, teams, roles (admin/member/viewer),
  archived users, data validation rules, audit log.
- **Integrations** — Gmail, Calendar, Drive, Sheets, Chat, LinkedIn, Slack,
  Zapier, Calendly, Google Forms, Typeform as connectable slots
  (Settings → Integrations).
- **API & automation** — REST API with API keys, outbound + inbound webhooks,
  trigger-based automations, MCP server (`POST /mcp`: find_deals, update_box,
  log_interaction, pipeline_summary), AI pipeline creator / autofill /
  deal summaries / formula writer (local stub or BYOK LLM key).
- **Import/export** — CSV import/export for pipelines, contacts, orgs, tasks;
  Google Sheets sync slot.
- **Mobile** — responsive web UI + PWA manifest + service worker (installable).
- **Security** — multi-user auth, roles, audit log, full data export
  (JSON) and account/data deletion.

## Bring-your-own-key (BYOK) slots — honest labelling

These need a live paid/external service, so MailPipe implements the slot plus
a working local demo/stub and never pretends the live call happened:

| Slot | Without a key | With a key |
|---|---|---|
| Real Gmail sending / Gmail API | Mail merge queues to the local outbox; send-later queues locally | Connect in Settings → Integrations (OAuth) |
| Live LLM calls (AI features) | Local stub, clearly labelled `local-stub` | Paste any provider key in Settings |
| LinkedIn enrichment | Public-domain stub (domain lookup) | LinkedIn API key in Settings |
| Google Drive / Sheets / Calendar live sync | Upload + CSV export + calendar view work locally | OAuth slots in Settings |
| Slack / Zapier live delivery | Webhook URLs stored; events logged to the box timeline | Paste a webhook URL in Settings |
| Native dialer (e.g. Google Voice) | Call logging + follow-up suggestions | Dialer slot — connect your provider |

## Not yet tested — you can test it yourself

- The Chrome extension inside a real Gmail account (injection, sidebar and
  API calls are exercised against the local server in tests, but no live
  Gmail session was used).
- Real Gmail OAuth sign-in and real email delivery (demo mode queues locally).
- Live AI model calls with a real LLM key (stub responses verified in tests).
- Live LinkedIn enrichment with a real key.
- Real Slack/Zapier webhook delivery to a live endpoint.
- Native mobile apps (iOS/Android) — the PWA is the mobile route; no App
  Store binaries are shipped.

## Tests

```bash
pip install -r requirements.txt
python -m pytest -q
```

41 tests, all offline: pipelines, stage moves, magic/formula columns, mail
merge rendering + tracking pixel, snippets, tasks, reports math, permissions,
API + MCP, extension manifest validity, CSV import, snooze/split/share,
send-later, inbound webhooks.

## Licence

MIT — see `LICENSE`. Clean-room implementation; no Streak branding, logos or
copy. See `COMPARISON.md` for the feature-by-feature comparison against the
original (83 features) and `RESEARCH.md` for the original's feature list.
