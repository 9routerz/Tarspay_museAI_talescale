// PWA install helper: registers the service worker and shows an
// "Install App" banner on mobile (Android prompt / iPhone instructions).
(function () {
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    });
  }

  const isStandalone =
    window.matchMedia("(display-mode: standalone)").matches ||
    window.navigator.standalone === true;
  if (isStandalone) return; // already running as the installed app
  try {
    if (localStorage.getItem("installBannerDismissed") === "1") return;
  } catch (e) {}

  let deferredPrompt = null;

  function showBanner(html, onInstall) {
    if (document.getElementById("installBanner")) return;
    const bar = document.createElement("div");
    bar.id = "installBanner";
    bar.style.cssText =
      "position:fixed;left:12px;right:12px;bottom:12px;z-index:9999;" +
      "background:#141a26;color:#eef2f8;border:1px solid #26314a;border-radius:14px;" +
      "padding:14px 16px;display:flex;gap:12px;align-items:center;" +
      "box-shadow:0 14px 40px rgba(0,0,0,.45);font-family:system-ui,-apple-system,'Segoe UI',sans-serif";
    bar.innerHTML =
      '<img src="/icons/icon-192.png" alt="" style="width:44px;height:44px;border-radius:10px">' +
      '<div style="flex:1;font-size:14px;line-height:1.35">' + html + "</div>" +
      (onInstall
        ? '<button id="installBtn" style="background:#2563eb;color:#fff;border:0;padding:10px 16px;border-radius:9px;font-weight:700;font-size:14px;cursor:pointer;min-height:44px">Install</button>'
        : "") +
      '<button id="installClose" aria-label="Close" style="background:transparent;color:#94a3bb;border:0;font-size:20px;cursor:pointer;padding:6px;min-height:44px">×</button>';
    document.body.appendChild(bar);
    document.getElementById("installClose").onclick = () => {
      bar.remove();
      try { localStorage.setItem("installBannerDismissed", "1"); } catch (e) {}
    };
    if (onInstall) document.getElementById("installBtn").onclick = onInstall;
  }

  // Android / Chrome: real install prompt.
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredPrompt = event;
    showBanner("<strong>My Wallets app install karein</strong><br>Home screen se seedha app ki tarah khulega.", async () => {
      if (!deferredPrompt) return;
      deferredPrompt.prompt();
      const choice = await deferredPrompt.userChoice.catch(() => null);
      deferredPrompt = null;
      const bar = document.getElementById("installBanner");
      if (bar) bar.remove();
      if (choice && choice.outcome === "accepted") {
        try { localStorage.setItem("installBannerDismissed", "1"); } catch (e) {}
      }
    });
  });

  window.addEventListener("appinstalled", () => {
    const bar = document.getElementById("installBanner");
    if (bar) bar.remove();
    try { localStorage.setItem("installBannerDismissed", "1"); } catch (e) {}
  });

  // iPhone / iPad Safari has no install prompt: show Add to Home Screen steps.
  const isIOS = /iphone|ipad|ipod/i.test(navigator.userAgent);
  if (isIOS) {
    window.addEventListener("load", () => {
      setTimeout(() => {
        showBanner(
          "<strong>My Wallets app install karein</strong><br>Neeche <strong>Share</strong> button dabayein, phir <strong>Add to Home Screen</strong> select karein.",
          null
        );
      }, 1200);
    });
  }
})();
