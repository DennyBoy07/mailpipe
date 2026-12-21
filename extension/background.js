// MailPipe background service worker — keeps the extension alive and
// passes messages between the popup and the Gmail content script.
chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.sync.get({ server: "http://127.0.0.1:5000" }, () => {});
});
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === "mailpipe-ping") sendResponse({ ok: true });
  return true;
});
