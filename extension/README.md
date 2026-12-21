# MailPipe Chrome extension

Free, open-source companion to the MailPipe server — a CRM sidebar inside Gmail.

## Install (developer mode)

1. Run the MailPipe server: `pip install -r requirements.txt && python app.py`
2. In MailPipe, go to **API** and create an API key.
3. Open `chrome://extensions`, enable **Developer mode**, click **Load unpacked** and pick this `extension/` folder.
4. Click the MailPipe icon in the toolbar, paste the server URL (`http://127.0.0.1:5000`) and your API key, save.
5. Open Gmail — a MailPipe sidebar appears on the right of every thread. It shows the linked pipeline box (stage, days in stage, activity), lets you add a box to a pipeline, add notes, and jump to the box in MailPipe.

## What it does

- `content.js` — injects the sidebar into `mail.google.com`, reads the thread id from the URL hash, calls `GET /api/v1/threads/<id>` and `POST /api/v1/pipelines/<id>/boxes`.
- `background.js` — MV3 service worker (message relay / keep-alive).
- `popup.html` / `popup.js` — server URL + API key settings (stored in `chrome.storage.sync`).
- `sidebar.css` — sidebar styling.

No data leaves your machine except calls to your own MailPipe server. No tracking, no third-party code.
