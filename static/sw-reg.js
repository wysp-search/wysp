// Lets the browser keep Wysp's offline page on this device. Nothing is sent anywhere.
(function () {
  "use strict";
  if (!("serviceWorker" in navigator)) return;
  if (location.protocol !== "https:" && location.hostname !== "localhost") return;
  window.addEventListener("load", function () {
    try { navigator.serviceWorker.register("/sw.js").catch(function () {}); } catch (e) {}
  });
})();
