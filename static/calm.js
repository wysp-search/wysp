// Smooth scrolling on phones: while the page is being scrolled, the soft blurred halo under the
// Neon Black light trail holds still (blur is costly to redraw every frame); the trail itself keeps moving.
// It carries on a moment after scrolling stops. Runs only in this browser; nothing is sent anywhere.
(function () {
  "use strict";
  var root = document.documentElement, t = null;
  window.addEventListener("scroll", function () {
    if (!t) root.classList.add("is-scrolling");
    clearTimeout(t);
    t = setTimeout(function () { root.classList.remove("is-scrolling"); t = null; }, 180);
  }, { passive: true });
})();
// Going Back to a page the phone kept in memory would show the old SafeSearch or weather town until a
// reload. Pages restored that way reload once so they show the choices that are saved now.
window.addEventListener("pageshow", function (ev) { if (ev.persisted) location.reload(); });
