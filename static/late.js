// Fills in the answer box when it was still being looked up as the results page showed.
// The page works without this: browsers without JavaScript wait a little longer for the box instead.
(function () {
  try {
    document.cookie = "js=1; Path=/; Max-Age=31536000; SameSite=Lax" + (location.protocol === "https:" ? "; Secure" : "");
    var slot = document.querySelector(".late-ans[data-late]");
    if (!slot || !window.fetch) return;
    slot.classList.add("waiting");
    fetch("/late?k=" + encodeURIComponent(slot.getAttribute("data-late")), { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        slot.classList.remove("waiting");
        if (d.answer) slot.innerHTML = d.answer;            // made by Wysp's own server, already escaped
        if (d.panel) {
          var side = document.querySelector(".serp-side"), old = side && side.querySelector(".panel-wiki");
          if (old) old.outerHTML = d.panel;
          else if (side) side.insertAdjacentHTML("afterbegin", d.panel);
        }
        if (!d.answer) slot.remove();
      })
      .catch(function () { slot.remove(); });
  } catch (e) {}
})();
