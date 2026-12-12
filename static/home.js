// Homepage tabs: picking any tab but All before you search swaps the
// "Did you know?" cards for that tab's Discover feed. All
// brings the cards back. The feeds are fetched quietly once the page has
// loaded, so a click shows them at once. Nothing is sent but the tab name.
(function () {
  var box = document.getElementById("home-blocks");
  var form = document.querySelector(".home-form");
  if (!box || !form || !window.fetch) return;
  var original = box.innerHTML, ready = {}, pending = {}, want = "all";
  var KINDS = ["images", "videos", "audio", "news", "books", "scholar"];
  var offered = KINDS.filter(function (k) { return form.querySelector('input[name="t"][value="' + k + '"]'); });

  function load(kind, tries) {
    if (ready[kind] || pending[kind]) return pending[kind];
    pending[kind] = fetch("/discover-part?t=" + kind, {credentials: "same-origin"})
      .then(function (r) { return r.ok ? r.text() : ""; })
      .then(function (html) {
        pending[kind] = null;
        if (html.indexOf('data-retry="1"') !== -1) {      // the server is still gathering; ask again shortly
          if (want === kind) paint(html, kind);
          if ((tries || 0) < 6) setTimeout(function () { load(kind, (tries || 0) + 1); }, 2500);
          return;
        }
        if (html) ready[kind] = html;
        if (want === kind) paint(html || original, kind);
      })
      .catch(function () { pending[kind] = null; if (want === kind) paint(original, "all"); });
    return pending[kind];
  }
  function paint(html, kind) {
    box.innerHTML = html;
    box.classList.toggle("is-disc", kind !== "all");
    box.classList.remove("is-loading");
  }
  function show(kind) {
    want = kind;
    if (offered.indexOf(kind) === -1) { paint(original, "all"); return; }
    if (ready[kind]) { paint(ready[kind], kind); return; }
    box.classList.add("is-loading");
    load(kind);
  }
  form.addEventListener("change", function (ev) {
    if (ev.target && ev.target.name === "t") show(ev.target.value);
  });
  var picked = form.querySelector('input[name="t"]:checked');   // e.g. after going Back
  if (picked && picked.value !== "all") show(picked.value);
  // Fetch the rest in the background, one after another, once the page is idle.
  var idle = window.requestIdleCallback || function (f) { setTimeout(f, 800); };
  idle(function () {
    offered.reduce(function (p, k) { return p.then(function () { return load(k); }); }, Promise.resolve());
  });
})();

// Tool icons: one row that scrolls sideways; edge fades and arrows show when more tools are hidden.
(function () {
  var wrap = document.querySelector(".tool-wrap");
  if (!wrap) return;
  var row = wrap.querySelector(".tool-row"), prev = wrap.querySelector(".tool-arrow.prev"), next = wrap.querySelector(".tool-arrow.next");
  function update() {
    var max = row.scrollWidth - row.clientWidth, x = row.scrollLeft;
    var l = max > 2 && x > 2, r = max > 2 && x < max - 2;
    wrap.classList.toggle("more-l", l); wrap.classList.toggle("more-r", r);
    prev.hidden = !l; next.hidden = !r;
  }
  function step(dir) { row.scrollBy({ left: dir * Math.max(140, row.clientWidth * 0.6), behavior: "smooth" }); }
  prev.addEventListener("click", function () { step(-1); });
  next.addEventListener("click", function () { step(1); });
  row.addEventListener("scroll", update, { passive: true });
  window.addEventListener("resize", update);
  update();
})();

// "Did you know?", Word of the day and On this day: one card at a time in a row that
// scrolls sideways and moves on by itself every 10 seconds. It pauses while you point at, touch or
// tab into a card, and never moves on its own for people who ask their device for reduced motion.
(function () {
  var box = document.getElementById("home-blocks");
  if (!box) return;
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var hold = false, timer = null;
  function parts() {
    var w = box.querySelector(".cards-wrap");
    if (!w) return null;
    return { row: w.querySelector(".cards-row"), prev: w.querySelector(".prev"), next: w.querySelector(".next"), dots: w.querySelectorAll(".cards-dots span") };
  }
  function idx(p) { return Math.round(p.row.scrollLeft / Math.max(1, p.row.clientWidth)); }
  function update() {
    var p = parts();
    if (!p) return;
    var n = p.row.children.length, i = idx(p);
    p.prev.hidden = i <= 0; p.next.hidden = i >= n - 1;
    for (var k = 0; k < p.dots.length; k++) p.dots[k].className = k === i ? "on" : "";
  }
  function go(i) {
    var p = parts();
    if (!p) return;
    var n = p.row.children.length;
    i = (i + n) % n;
    p.row.scrollTo({ left: i * p.row.clientWidth, behavior: reduce ? "auto" : "smooth" });
  }
  function restart() {
    clearInterval(timer);
    if (reduce) return;
    timer = setInterval(function () {
      var p = parts();
      if (!p || hold || document.hidden || box.classList.contains("is-disc")) return;
      go(idx(p) + 1);
    }, 10000);
  }
  box.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest(".cards-wrap .tool-arrow");
    var p = parts();
    if (!b || !p) return;
    go(idx(p) + (b.classList.contains("next") ? 1 : -1));
    restart();
  });
  box.addEventListener("scroll", update, true);
  box.addEventListener("mouseenter", function () { hold = true; });
  box.addEventListener("mouseleave", function () { hold = false; });
  box.addEventListener("focusin", function () { hold = true; });
  box.addEventListener("focusout", function () { hold = false; });
  box.addEventListener("touchstart", function () { hold = true; }, { passive: true });
  box.addEventListener("touchend", function () { hold = false; restart(); }, { passive: true });
  window.addEventListener("resize", update);
  if (window.MutationObserver) new MutationObserver(update).observe(box, { childList: true });
  update();
  restart();
})();

// Arrange tools: anyone can put their most-used tools first. The order is kept only in
// this browser (localStorage "wysp-tool-order") and is never sent to Wysp.
(function () {
  var wrap = document.querySelector(".tool-wrap");
  if (!wrap || !window.localStorage) return;
  var row = wrap.querySelector(".tool-row"), edit = wrap.querySelector(".tool-edit"), bar = wrap.querySelector(".tool-editbar");
  if (!row || !edit || !bar) return;
  var KEY = "wysp-tool-order";
  function key(li) { var a = li.querySelector("a"); return a ? a.getAttribute("href") : ""; }
  var lis = function () { return [].slice.call(row.children); };
  var deflt = lis().map(key);
  function apply(order) {
    var map = {};
    lis().forEach(function (li) { map[key(li)] = li; });
    order.concat(deflt).forEach(function (k) { if (map[k]) { row.appendChild(map[k]); delete map[k]; } });
    window.dispatchEvent(new Event("resize"));
  }
  function saved() { try { var v = JSON.parse(localStorage.getItem(KEY)); return Array.isArray(v) ? v : null; } catch (e) { return null; } }
  // The row snaps to its tools, so after moving them the browser keeps the tool it had snapped to (the old first
  // one) in view, which left the row scrolled partway. A saved order always starts at the far left.
  function toStart() { row.scrollLeft = 0; window.dispatchEvent(new Event("resize")); }
  if (saved()) { apply(saved()); toStart(); requestAnimationFrame(toStart); }
  edit.hidden = false;

  var dragging = null;
  function move(li, d) {
    var sib = d < 0 ? li.previousElementSibling : li.nextElementSibling;
    if (!sib) return;
    row.insertBefore(li, d < 0 ? sib : sib.nextElementSibling);
    var btn = li.querySelector(d < 0 ? ".tm-l" : ".tm-r");
    if (btn) btn.focus();
    li.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  function start() {
    wrap.classList.add("editing"); bar.hidden = false; edit.hidden = true;
    lis().forEach(function (li) {
      var name = li.textContent.trim(), c = document.createElement("span");
      c.className = "tm";
      c.innerHTML = '<button type="button" class="tm-l">‹</button><button type="button" class="tm-r">›</button>';
      c.firstChild.setAttribute("aria-label", "Move " + name + " left");
      c.lastChild.setAttribute("aria-label", "Move " + name + " right");
      li.appendChild(c);
      li.draggable = true;
    });
  }
  function stop() {
    wrap.classList.remove("editing"); bar.hidden = true; edit.hidden = false;
    lis().forEach(function (li) { var c = li.querySelector(".tm"); if (c) c.remove(); li.draggable = false; });
    window.dispatchEvent(new Event("resize"));
  }
  edit.addEventListener("click", start);
  bar.querySelector(".tool-done").addEventListener("click", function () {
    var order = lis().map(key);
    try { if (order.join() === deflt.join()) localStorage.removeItem(KEY); else localStorage.setItem(KEY, JSON.stringify(order)); } catch (e) {}
    stop();
  });
  bar.querySelector(".tool-reset").addEventListener("click", function () {
    try { localStorage.removeItem(KEY); } catch (e) {}
    apply(deflt); toStart();
  });
  row.addEventListener("click", function (ev) {
    if (!wrap.classList.contains("editing")) return;
    var b = ev.target.closest && ev.target.closest(".tm button");
    ev.preventDefault();
    if (b) move(b.closest("li"), b.classList.contains("tm-l") ? -1 : 1);
  });
  row.addEventListener("dragstart", function (ev) {
    if (!wrap.classList.contains("editing")) return;
    dragging = ev.target.closest("li");
    if (dragging) { dragging.classList.add("dragging"); try { ev.dataTransfer.setData("text/plain", ""); ev.dataTransfer.effectAllowed = "move"; } catch (e) {} }
  });
  row.addEventListener("dragover", function (ev) {
    if (!dragging) return;
    ev.preventDefault();
    var over = ev.target.closest && ev.target.closest("li");
    if (!over || over === dragging) return;
    var r = over.getBoundingClientRect();
    row.insertBefore(dragging, ev.clientX < r.left + r.width / 2 ? over : over.nextElementSibling);
  });
  row.addEventListener("dragend", function () { if (dragging) dragging.classList.remove("dragging"); dragging = null; });
})();
