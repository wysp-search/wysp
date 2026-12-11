// Hides a picture tile whose picture didn't load, so the grid never shows broken boxes.
// Runs only in this browser and sends nothing anywhere.
(function () {
  "use strict";
  function drop(img) {
    var tile = img.closest(".img-grid > li, .mrow > li");
    if (tile) tile.remove(); else img.style.visibility = "hidden";
  }
  document.addEventListener("error", function (ev) {
    var t = ev.target;
    if (t && t.tagName === "IMG" && t.closest(".img-grid, .mrow")) drop(t);
  }, true);
  function sweep() {
    document.querySelectorAll(".img-grid img, .mrow img").forEach(function (img) {
      if (img.complete && img.naturalWidth === 0 && img.getAttribute("src")) drop(img);
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", sweep); else sweep();
  window.addEventListener("load", sweep);
})();
