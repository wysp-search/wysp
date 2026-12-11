// Today on Wysp: "Save to my shelf" for the book of the day. The book's text is kept in this
// browser's own cache ("wysp-saved") and listed in localStorage ("wysp-saved-books"), so the offline
// corner can show it with no connection. Nothing is sent to Wysp except the request for the book itself,
// and Wysp keeps no record of who saved what.
(function () {
  "use strict";
  var SAVED = "wysp-saved";
  function load() { try { var v = JSON.parse(localStorage.getItem("wysp-saved-books")); return Array.isArray(v) ? v : []; } catch (e) { return []; } }
  function store(v) { try { localStorage.setItem("wysp-saved-books", JSON.stringify(v)); return true; } catch (e) { return false; } }
  function has(gid) { return load().some(function (s) { return s.gid === gid; }); }

  // A picture that can't be loaded is removed, so no broken boxes show.
  function drop(img) { var box = img.closest(".td-thumb") || img; box.remove(); }
  document.addEventListener("error", function (ev) { var t = ev.target; if (t && t.tagName === "IMG" && t.closest(".td-card")) drop(t); }, true);
  function sweep() { document.querySelectorAll(".td-card img").forEach(function (img) { if (img.complete && img.naturalWidth === 0) drop(img); }); }
  window.addEventListener("load", sweep); if (document.readyState === "complete") sweep();

  // Music albums: the track buttons switch what the one player plays.
  document.querySelectorAll(".td-tracks").forEach(function (ol) {
    var audio = ol.parentNode.querySelector(".td-audio");
    if (!audio) return;
    ol.addEventListener("click", function (ev) {
      var b = ev.target.closest && ev.target.closest(".td-track");
      if (!b) return;
      ol.querySelectorAll(".td-track").forEach(function (x) { x.setAttribute("aria-pressed", x === b ? "true" : "false"); });
      audio.src = b.getAttribute("data-src");
      var p = audio.play(); if (p && p.catch) p.catch(function () {});
    });
    audio.addEventListener("ended", function () {
      var all = [].slice.call(ol.querySelectorAll(".td-track")), i = all.findIndex(function (x) { return x.getAttribute("aria-pressed") === "true"; });
      if (i >= 0 && i + 1 < all.length) all[i + 1].click();
    });
  });
  // Only one thing plays at a time.
  document.addEventListener("play", function (ev) {
    document.querySelectorAll(".td-card video, .td-card audio").forEach(function (m) { if (m !== ev.target && !m.paused) m.pause(); });
  }, true);

  var btn = document.querySelector(".td-save");
  if (!btn || !window.caches || !window.fetch || !window.localStorage) return;
  var note = document.querySelector(".td-saved"), gid = btn.getAttribute("data-gid"), url = "/today/book/" + gid + ".json";

  function say(text, link, label) {
    note.textContent = text;
    if (link) { var a = document.createElement("a"); a.href = link; a.textContent = label; note.appendChild(document.createTextNode(" ")); note.appendChild(a); }
  }
  function show() {
    var on = has(gid);
    btn.textContent = on ? "Remove from my shelf" : "Save to my shelf";
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    if (on) say("On your shelf in this browser.", "/offline#read-g" + gid, "Read it in the offline corner");
  }

  btn.hidden = false;
  show();
  btn.addEventListener("click", function () {
    if (has(gid)) {
      store(load().filter(function (s) { return s.gid !== gid; }));
      caches.open(SAVED).then(function (c) { return c.delete(url); }).catch(function () {});
      say("Removed from this browser.");
      show();
      return;
    }
    btn.disabled = true;
    say("Saving…");
    fetch(url, { credentials: "same-origin" }).then(function (r) {
      if (!r.ok) throw new Error("not ready");
      return caches.open(SAVED).then(function (c) { return c.put(url, r.clone()); }).then(function () { return r.json(); });
    }).then(function (d) {
      var list = load().filter(function (s) { return s.gid !== gid; });
      list.push({ gid: gid, title: btn.getAttribute("data-title"), author: btn.getAttribute("data-author"), blurb: btn.getAttribute("data-blurb"), day: document.querySelector(".td-date") ? document.querySelector(".td-date").textContent : "" });
      if (!store(list)) throw new Error("storage full");
      btn.disabled = false;
      show();
      say("Saved. It stays on this device, even offline.", "/offline#read-g" + gid, "Read it in the offline corner");
    }).catch(function () {
      btn.disabled = false;
      say("Couldn't save the book just now. You can still read it at Project Gutenberg.");
    });
  });
})();
