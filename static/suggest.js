// Suggestions as you type. The letters go only to askwysp.org, which answers from its own
// list and Wikipedia titles. Nothing is written down. Without JavaScript the search box
// simply works as before.
(function () {
  // Tells Wysp this browser runs JavaScript (just "js=1", the same for everyone), so a slow
  // answer box can fill in after the results show instead of holding up the page.
  try { if (!/(?:^|;\s*)js=1/.test(document.cookie)) document.cookie = "js=1; Path=/; Max-Age=31536000; SameSite=Lax" + (location.protocol === "https:" ? "; Secure" : ""); } catch (e) {}
})();
(function () {
  "use strict";
  var boxes = document.querySelectorAll('form[role="search"] input[name="q"]');
  if (!boxes.length || !window.fetch) return;
  var n = 0;
  boxes.forEach(function (input) {
    var form = input.form, list = document.createElement("ul"), id = "sug-" + (++n), items = [], pick = -1, timer = null, last = "", ctl = null;
    list.id = id; list.className = "sug"; list.setAttribute("role", "listbox"); list.hidden = true;
    input.setAttribute("role", "combobox"); input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-controls", id); input.setAttribute("aria-expanded", "false");
    (input.closest(".sbox") || form).appendChild(list);

    function close() { list.hidden = true; pick = -1; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); }
    function mark() {
      Array.prototype.forEach.call(list.children, function (li, i) { li.setAttribute("aria-selected", i === pick ? "true" : "false"); });
      if (pick >= 0) input.setAttribute("aria-activedescendant", id + "-" + pick); else input.removeAttribute("aria-activedescendant");
    }
    function show(words) {
      items = words; list.textContent = "";
      if (!words.length || document.activeElement !== input) { close(); return; }
      words.forEach(function (w, i) {
        var li = document.createElement("li"), typed = input.value.trim().toLowerCase();
        li.id = id + "-" + i; li.setAttribute("role", "option");
        if (typed && w.indexOf(typed) === 0) {
          li.appendChild(document.createTextNode(w.slice(0, typed.length)));
          var b = document.createElement("b"); b.textContent = w.slice(typed.length); li.appendChild(b);
        } else { li.textContent = w; }
        li.addEventListener("mousedown", function (ev) { ev.preventDefault(); go(w); });
        list.appendChild(li);
      });
      pick = -1; mark(); list.hidden = false; input.setAttribute("aria-expanded", "true");
    }
    function go(w) { input.value = w; close(); if (form.requestSubmit) form.requestSubmit(); else form.submit(); }
    function ask() {
      var t = input.value.trim();
      if (t === last) return;
      last = t;
      if (t.length < 2) { show([]); return; }
      if (ctl && ctl.abort) ctl.abort();
      ctl = window.AbortController ? new AbortController() : null;
      fetch("/suggest?q=" + encodeURIComponent(t), { credentials: "same-origin", signal: ctl ? ctl.signal : undefined })
        .then(function (r) { return r.ok ? r.json() : []; })
        .then(function (w) { if (input.value.trim() === t) show(Array.isArray(w) ? w : []); })
        .catch(function () {});
    }
    input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(ask, 140); });
    input.addEventListener("keydown", function (ev) {
      if (list.hidden) return;
      if (ev.key === "ArrowDown") { pick = (pick + 1) % items.length; mark(); ev.preventDefault(); }
      else if (ev.key === "ArrowUp") { pick = pick <= 0 ? items.length - 1 : pick - 1; mark(); ev.preventDefault(); }
      else if (ev.key === "Enter" && pick >= 0) { ev.preventDefault(); go(items[pick]); }
      else if (ev.key === "Escape") { close(); }
    });
    input.addEventListener("blur", function () { setTimeout(close, 120); });
  });
})();
