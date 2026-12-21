// MailPipe popup — save server URL + API key into chrome.storage.
document.addEventListener("DOMContentLoaded", () => {
  chrome.storage.sync.get({ server: "http://127.0.0.1:5000", apiKey: "" }, (v) => {
    document.getElementById("server").value = v.server;
    document.getElementById("apiKey").value = v.apiKey;
  });
  document.getElementById("save").addEventListener("click", () => {
    chrome.storage.sync.set({
      server: document.getElementById("server").value.trim(),
      apiKey: document.getElementById("apiKey").value.trim(),
    }, () => { document.getElementById("status").textContent = "Saved. Reload Gmail to use the sidebar."; });
  });
});
