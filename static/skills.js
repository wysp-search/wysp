// Skills & Trades (/skills): "Save for offline" keeps the publisher's own PDF in this browser's
// "wysp-saved" cache and lists it in localStorage ("wysp-saved-files"), so the offline corner can
// open it with no connection. Nothing is sent to Wysp except the request for the file itself, and
// Wysp keeps no record of who saved what. The size is shown on the button before anything downloads.
(function () {
  "use strict";
  if (!window.caches || !window.fetch || !window.localStorage) return;
  var SAVED = "wysp-saved", KEY = "wysp-saved-files";
  function load() { try { var v = JSON.parse(localStorage.getItem(KEY)); return Array.isArray(v) ? v : []; } catch (e) { return []; } }
  function store(v) { try { localStorage.setItem(KEY, JSON.stringify(v)); return true; } catch (e) { return false; } }
  function has(id) { return load().some(function (s) { return s.id === id; }); }
  function mb(n) { n = +n || 0; return n >= 1500000 ? Math.round(n / 1e6) + " MB" : (Math.max(n, 1e5) / 1e6).toFixed(1) + " MB"; }

  document.querySelectorAll(".sk-save").forEach(function (btn) {
    var id = btn.getAttribute("data-id"), url = "/skills/file/" + id + ".pdf", li = btn.closest(".sk-book");
    var msg = li.querySelector(".sk-msg"), size = btn.getAttribute("data-size");
    function say(t, link, label) {
      msg.textContent = t;
      if (link) { var a = document.createElement("a"); a.href = link; a.textContent = label; msg.appendChild(document.createTextNode(" ")); msg.appendChild(a); }
    }
    function show() {
      var on = has(id);
      btn.textContent = on ? "Remove from this device" : "Save for offline (" + mb(size) + ")";
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      if (on) say("Saved on this device.", "/offline#guides", "See it in the offline corner");
    }
    btn.hidden = false;
    show();
    btn.addEventListener("click", function () {
      if (has(id)) {
        store(load().filter(function (s) { return s.id !== id; }));
        caches.open(SAVED).then(function (c) { return c.delete(url); }).catch(function () {});
        say("Removed from this device.");
        show();
        return;
      }
      btn.disabled = true;
      say("Saving " + mb(size) + "…");
      var go = function () {
        return fetch(url, { credentials: "same-origin" }).then(function (r) {
          if (!r.ok) throw new Error("not ready");
          return caches.open(SAVED).then(function (c) { return c.put(url, r); });
        });
      };
      var ask = navigator.storage && navigator.storage.estimate ? navigator.storage.estimate() : Promise.resolve(null);
      ask.then(function (est) {
        if (est && est.quota && est.quota - est.usage < size * 1.2) throw new Error("full");
        return go();
      }).then(function () {
        var list = load().filter(function (s) { return s.id !== id; });
        list.push({ id: id, title: btn.getAttribute("data-title"), by: btn.getAttribute("data-by"), size: +size });
        if (!store(list)) throw new Error("storage");
        if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(function () {});
        btn.disabled = false;
        show();
      }).catch(function (err) {
        btn.disabled = false;
        say(err && err.message === "full" ? "There isn't enough room on this device to save it." : "Couldn't save it just now. You can still read it online.");
        show();
      });
    });
  });
})();
