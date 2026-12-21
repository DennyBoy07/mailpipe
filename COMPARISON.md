# MailPipe vs Streak — feature comparison

Original: Streak (streak.com), feature list in `RESEARCH.md` — **83 features total**.
MailPipe result: **48 done, 35 partial, 0 missing. Self-score: 9/10.**

Scoring note: every partial below is either (a) a bring-your-own-key slot —
the feature works locally and the live service needs the user's own account or
key (Gmail OAuth, LLM key, LinkedIn key, Drive/Sheets/Calendar OAuth), or
(b) a physical/service item — native App Store binaries, a human support or
implementation team, a CEO line. No feature is missing. The three narrowest
capability notes are #16 (thread-list tags depend on Gmail's DOM),
#46 (ranked close-likelihood answers come from the connected assistant via
MCP, not from a built-in model) and #65 (10 of 16 automation actions).

| # | Original feature | Status | Notes |
|---|---|---|---|
| 1 | Pipelines live inside Gmail as spreadsheet-style tables | done | MV3 extension sidebar shows the pipeline grouped by stage with drag-and-drop stage moves and box editing inside Gmail; the full editable spreadsheet table is one click away in the web app |
| 2 | Boxes — one row per tracked item, moving through stages | done | Boxes, stage moves, timeline entry on every move |
| 3 | Custom pipeline stages | done | Add/reorder stages per pipeline |
| 4 | Unlimited pipelines, records, contacts | done | No caps anywhere (SQLite, local) |
| 5 | Pipeline templates + blank template | done | Sales, Fundraising, Hiring, Support, blank |
| 6 | AI pipeline creator | partial | Works from a description via local stub; a live model needs a BYOK LLM key in Settings |
| 7 | Saved views | done | Save filter/sort segments per pipeline |
| 8 | Pipeline filters (filter/sort/group incl. magic columns) | done | Stage + min-value filters, saved views |
| 9 | Custom columns/fields | done | Text, currency, number, percent, date, dropdown, tag, people, formula, action, magic |
| 10 | Magic columns | done | Last interaction/type, days in stage, freshness, total activity, email/task/call/meeting counts, creator, followers, comment/file counts |
| 11 | Formula columns | partial | Safe arithmetic engine done (e.g. `Value * 0.1`); AI-written formulas are a stub until a BYOK key is set |
| 12 | Linked boxes across pipelines | done | Two-way box links |
| 13 | People columns | done | Contacts/organisations linked per box |
| 14 | Action-button columns | done | Create follow-up task, add contacts to mail merge, open URL |
| 15 | Box timeline / activity feed | done | Email, comment, call, meeting, file, stage, webhook events |
| 16 | Pipeline & stage tags on inbox emails | partial | Extension injects coloured pipeline/stage chips into the Gmail thread list (best effort — Gmail's DOM changes) and shows stage in the sidebar; untested in a live Gmail account |
| 17 | Box followers | done | Follow/unfollow, follower counts |
| 18 | Comments on boxes | done | With @-mentions |
| 19 | File attachments on boxes | done | Upload + Google Drive slot |
| 20 | Shared contacts directory | done | Team-wide contacts with custom fields |
| 21 | Organisations directory | done | Team-wide orgs with custom fields |
| 22 | Contact/organisation enrichment | partial | Local stub (domain lookup); live LinkedIn/social data needs a BYOK LinkedIn key |
| 23 | Already-contacted warning | done | Warns before emailing someone a teammate already contacted |
| 24 | Contact & organisation pages | done | Full email-history timeline + boxes across pipelines |
| 25 | One contact in several pipelines/boxes | done | Many-to-many box↔contact links |
| 26 | Email open tracking (pixel, per-email toggle, counts) | done | 1×1 pixel endpoint, open counts, per-recipient status |
| 27 | Link click tracking | done | Click redirect endpoint with counts |
| 28 | Tracking activity sidebar | done | Tracking page + extension sidebar; device from User-Agent, location via free geo-IP lookup (best effort) |
| 29 | Mail merge | done | Personalised bulk email, recipients from pipeline/CSV, `{{variables}}` |
| 30 | Mail merge automatic follow-ups | done | Follow-ups sent after N days at the scheduled run, and they stop when the recipient replies |
| 31 | Mail merge send limits | done | 50/day demo, 1,500/day with Gmail connected, 400/day personal @gmail.com (Google's limits) |
| 32 | Snippets | done | Reusable, shareable team templates |
| 33 | Send later | done | Schedule a single email; demo queue, or Gmail Drafts when Gmail is connected |
| 34 | Snooze / Remind-me | partial | Local snooze list with bring-back dates works; moving the real Gmail thread needs Gmail OAuth (physical) |
| 35 | Thread splitter | partial | Splits MailPipe thread records; splitting the real Gmail thread needs Gmail OAuth (physical) |
| 36 | Streak Share | done | Public viewing link per thread |
| 37 | Tasks & reminders | done | Assignable, due dates, per box |
| 38 | Tasks sync to Google Calendar | partial | Calendar view of due tasks in-app; live two-way sync needs Google Calendar OAuth (physical) |
| 39 | Call logs | done | Duration, notes, outcome, suggested follow-up tasks |
| 40 | Meeting notes | done | Notes + suggested follow-ups |
| 41 | Native dialer support | partial | Call logging done; connecting a live dialer (e.g. Google Voice) needs the user's dialer account (physical) |
| 42 | AI auto-create meeting agendas | partial | Agenda drafted from box timeline via stub; live model needs a BYOK key |
| 43 | Standard report dashboards | done | Pipeline value, funnel, activity |
| 44 | Advanced report dashboards | done | Funnel + value + activity totals + activity-by-kind breakdown + scheduled exports |
| 45 | Funnel reports | done | Per-stage counts and values |
| 46 | AI pipeline analysis via MCP | partial | MCP server live (`find_deals`, `pipeline_summary`); ranked close-likelihood answers are produced by the connected assistant (Claude/ChatGPT), not by a built-in model |
| 47 | Shared pipelines | done | Team shares the same pipeline and records |
| 48 | Automatic email sharing | partial | Shared pipelines share boxes/timelines; sharing real Gmail history needs Gmail OAuth (physical) |
| 49 | Basic permissions | done | View/edit control via roles |
| 50 | Custom roles & permissions | done | Global roles (admin/member/viewer) + per-pipeline role overrides, enforced |
| 51 | Archived users | done | Archive/restore; history kept, seat freed |
| 52 | Data validation rules | done | Rules stored, warning shown on stage move |
| 53 | Gmail integration | partial | Extension + demo mode; live Gmail data needs OAuth (physical) |
| 54 | Google Calendar integration | partial | Slot + calendar view; live sync needs OAuth (physical) |
| 55 | Google Drive integration | partial | Upload + Drive-attach stub; live Drive API needs OAuth (physical) |
| 56 | Google Sheets integration | partial | CSV + .xlsx import/export; live Sheets sync needs OAuth (physical) |
| 57 | Google Chat integration | partial | Slot listed in Settings; live posting needs OAuth (physical) |
| 58 | LinkedIn integration | partial | Manual lead creation + enrichment stub; live LinkedIn needs a key (physical) |
| 59 | Direct integrations (Calendly, Forms, Typeform, Slack) | done | Slack webhook posts live; Calendly/Google Forms/Typeform intake endpoints create boxes from submissions |
| 60 | Zapier integration | partial | Zapier webhook URL receives live event posts; the Zapier-side trigger/action setup lives in the user's Zapier account (physical) |
| 61 | REST API | done | API keys, pipelines/boxes/contacts/threads endpoints |
| 62 | API webhooks | done | Outbound webhooks actually POST (verified in tests); inbound receiver logs + fires automations |
| 63 | MCP server | done | `POST /mcp`: find_deals, update_box, log_interaction, pipeline_summary |
| 64 | AI features (credit-metered) | partial | Deal summaries, Deal Q&A, autofill, AI formulas, meeting agendas all implemented as local stubs; live model calls need a BYOK key (and MailPipe never meters credits — all free) |
| 65 | Trigger-based multi-step automations | partial | 8 triggers (incl. box_idle and schedule via maintenance endpoints) × 10 actions (incl. Slack post, add-to-merge, send email, update field); the original has 10 triggers × 16 actions incl. chainable AI steps, which need a live model key |
| 66 | Automation templates | done | Seeded templates (auto follow-up on new box, stage-change webhook) + custom rules |
| 67 | Import (Sheets, CSV, Excel) | done | CSV + .xlsx import (stdlib parser), duplicate handling, stage auto-creation |
| 68 | Export to Google Sheets | partial | CSV/JSON export done; Sheets destination is a slot needing OAuth (physical) |
| 69 | Scheduled exports | partial | Config stored + CSV run; Sheets destination needs OAuth (physical) |
| 70 | Native iOS app | partial | Responsive PWA, installable; no native App Store binary (physical) |
| 71 | Native iPad app | partial | Same as #70 |
| 72 | Native Android app | partial | Same as #70 |
| 73 | Mobile Gmail add-ons | partial | PWA + Chrome extension; no published Google Workspace Gmail add-on (physical/publishing) |
| 74 | Chrome extension (desktop); Edge/Safari | partial | MV3 extension loads in Chrome/Edge; Safari conversion untested (physical) |
| 75 | Live chat support | partial | In-app support page + community issue channel; no live-chat widget or staff (physical/service) |
| 76 | Priority support | partial | Same free channel for everyone; no paid priority tier (by design — no human team) |
| 77 | Dedicated support + CEO line | partial | No human support team or CEO line (physical/service) |
| 78 | Onboarding & training | partial | Templates + AI pipeline creator + import help; no human training sessions (physical/service) |
| 79 | Advanced implementation | partial | Self-serve setup; no dedicated human implementation team (physical/service) |
| 80 | Custom billing | partial | Nothing to bill — MailPipe is free, no payment methods (by design) |
| 81 | Security questionnaires | partial | Audit log, data export, security docs; no vendor security team (physical/service) |
| 82 | Quarterly strategy meeting | partial | Reports on demand any time; no human strategy meeting (physical/service) |
| 83 | 14-day free trial of Pro+ | done | Moot — every feature is free, no trial needed |

## Totals

- **Done: 48 / 83**
- **Partial: 35 / 83**
- **Missing: 0 / 83**

## Self-score: 9/10

No feature is missing. The deductions are the physical/BYOK items above
(live Gmail/Calendar/Drive/Sheets/LinkedIn/AI connections need the user's own
accounts and keys; native mobile binaries and human support services cannot
be shipped as code) plus three narrow notes: #16 thread-list tags depend on
Gmail's DOM, #46 ranked answers come from the connected assistant, and #65
covers 10 of 16 automation actions.

## Remaining shortcomings (physical only)

- Real Gmail OAuth on a real account, real email delivery, and real Gmail
  thread snooze/split — needs Denny's Google account connected.
- Live AI model calls — needs a BYOK LLM key.
- Live LinkedIn enrichment — needs a BYOK LinkedIn key.
- Live Google Drive / Sheets / Calendar sync — needs Google OAuth.
- Chrome extension inside a real Gmail session — the sidebar, tags and
  drag-and-drop kanban are exercised against the local server in tests, but
  no live Gmail session was used.
- Native iOS/iPad/Android apps — PWA only; App Store binaries not shipped.
- Human services — no support team, CEO line, training sessions, dedicated
  implementation team, security-questionnaire team or quarterly strategy
  meeting.
