// Little tools for Wysp answers: timer, stopwatch, tip calculator, colour picker, translate, live clocks,
// word counter, random picker, world clock and periodic table.
// Everything runs on the visitor's own device. Nothing is sent anywhere.
(function () {
  "use strict";
  if (window.__wyspTools) return;
  window.__wyspTools = true;

  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function hms(s) {
    s = Math.max(0, Math.ceil(s));
    var h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
    return h ? h + ":" + pad(m) + ":" + pad(x) : m + ":" + pad(x);
  }
  function beep() {
    try {
      var C = window.AudioContext || window.webkitAudioContext, ctx = new C();
      [0, 0.35, 0.7].forEach(function (t) {
        var o = ctx.createOscillator(), g = ctx.createGain();
        o.frequency.value = 880; o.connect(g); g.connect(ctx.destination);
        g.gain.setValueAtTime(0.25, ctx.currentTime + t); g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + t + 0.3);
        o.start(ctx.currentTime + t); o.stop(ctx.currentTime + t + 0.3);
      });
    } catch (e) {}
  }

  function timer(box) {
    var total = parseInt(box.getAttribute("data-secs"), 10) || 300, left = total, end = 0, tick = null;
    var show = box.querySelector(".t-show"), btns = box.querySelector(".t-btns"), title = document.title;
    btns.hidden = false;
    function draw() { show.textContent = hms(left); }
    function run() {
      left = (end - Date.now()) / 1000;
      if (left <= 0) {
        left = 0; clearInterval(tick); tick = null; draw();
        box.classList.add("done"); show.textContent = "Time's up!"; document.title = "⏰ Time's up!"; beep();
        return;
      }
      draw(); document.title = hms(left) + " · " + title;
    }
    btns.addEventListener("click", function (ev) {
      var b = ev.target.closest("button"); if (!b) return;
      var act = b.getAttribute("data-act"), add = parseInt(b.getAttribute("data-add") || "0", 10);
      if (add) { left += add; if (tick) end += add * 1000; draw(); return; }
      if (act === "start" && !tick && left > 0) { end = Date.now() + left * 1000; tick = setInterval(run, 200); box.classList.remove("done"); }
      if (act === "pause" && tick) { clearInterval(tick); tick = null; document.title = title; }
      if (act === "reset") { clearInterval(tick); tick = null; left = total; draw(); box.classList.remove("done"); document.title = title; }
    });
    draw();
  }

  function stopwatch(box) {
    var show = box.querySelector(".t-show"), btns = box.querySelector(".t-btns"), laps = box.querySelector(".laps");
    var start = 0, before = 0, tick = null;
    btns.hidden = false;
    function now() { return before + (tick ? Date.now() - start : 0); }
    function fmt(ms) { var t = ms / 1000; return hms(Math.floor(t)).replace(/^(\d+:\d\d)$/, "$1") + "." + Math.floor(ms % 1000 / 100); }
    function draw() { var ms = now(); show.textContent = (Math.floor(ms / 60000)) + ":" + pad(Math.floor(ms / 1000) % 60) + "." + Math.floor(ms % 1000 / 100); }
    var startBtn = btns.querySelector('[data-act="start"]');
    btns.addEventListener("click", function (ev) {
      var b = ev.target.closest("button"); if (!b) return;
      var act = b.getAttribute("data-act");
      if (act === "start") {
        if (tick) { before = now(); clearInterval(tick); tick = null; startBtn.textContent = "Start"; }
        else { start = Date.now(); tick = setInterval(draw, 100); startBtn.textContent = "Stop"; }
      }
      if (act === "lap" && tick) { var li = document.createElement("li"); li.textContent = show.textContent; laps.appendChild(li); }
      if (act === "reset") { clearInterval(tick); tick = null; before = 0; startBtn.textContent = "Start"; laps.textContent = ""; draw(); }
      draw();
    });
  }

  function tip(box) {
    var form = box.querySelector(".tip-form"), out = box.querySelector(".tip-out"), list = box.querySelector(".tip-list");
    function num(name) { var v = parseFloat((form.elements[name].value || "").replace(/[$,]/g, "")); return isFinite(v) ? v : 0; }
    function calc() {
      var bill = num("bill"), pct = num("pct"), people = Math.max(1, Math.round(num("people")) || 1);
      if (!bill) { out.hidden = true; return; }
      var t = bill * pct / 100, total = bill + t;
      out.hidden = false; if (list) list.hidden = true;
      out.textContent = "$" + t.toFixed(2) + " tip · $" + total.toFixed(2) + " total" + (people > 1 ? " · $" + (total / people).toFixed(2) + " each" : "");
    }
    form.addEventListener("input", calc);
    form.addEventListener("submit", function (ev) { ev.preventDefault(); calc(); });
    calc();
  }

  function color(box) {
    var input = box.querySelector('input[type="color"]'), sw = box.querySelector(".swatch");
    function hsl(r, g, b) {
      r /= 255; g /= 255; b /= 255;
      var mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, h = 0, s = 0;
      if (mx !== mn) {
        var d = mx - mn; s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
        h = mx === r ? (g - b) / d + (g < b ? 6 : 0) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
      }
      return [Math.round(h * 60), Math.round(s * 100), Math.round(l * 100)];
    }
    function paint(hex) {
      var r = parseInt(hex.substr(1, 2), 16), g = parseInt(hex.substr(3, 2), 16), b = parseInt(hex.substr(5, 2), 16), x = hsl(r, g, b);
      sw.style.background = hex;
      box.querySelector(".c-hex").textContent = hex.toUpperCase();
      box.querySelector(".c-rgb").textContent = "rgb(" + r + ", " + g + ", " + b + ")";
      box.querySelector(".c-hsl").textContent = "hsl(" + x[0] + ", " + x[1] + "%, " + x[2] + "%)";
    }
    input.hidden = false;
    input.addEventListener("input", function () { paint(input.value); });
    sw.addEventListener("click", function () { input.click(); });
    paint(input.value);
  }

  function clocks() {
    var els = document.querySelectorAll("[data-clock]");
    if (!els.length || !window.Intl) return;
    function draw() {
      els.forEach(function (el) {
        var tz = el.getAttribute("data-clock");
        try { el.textContent = new Date().toLocaleTimeString("en-US", tz ? { timeZone: tz, hour: "numeric", minute: "2-digit" } : { hour: "numeric", minute: "2-digit" }); } catch (e) {}
      });
    }
    setInterval(draw, 15000);
  }

  // ---- calculator: a small parser (no eval), degrees for trig ----
  function calcEval(src, ans) {
    var s = String(src).replace(/=\s*$/, "").replace(/×/g, "*").replace(/÷/g, "/").replace(/−/g, "-").replace(/π/g, "pi")
      .replace(/√/g, "sqrt").replace(/,/g, "").toLowerCase().trim();
    if (!s) return null;
    var toks = s.match(/\d*\.?\d+(?:e[+-]?\d+)?|[a-z]+|[-+*/^%()]/g);
    if (!toks || toks.join("") !== s.replace(/\s+/g, "")) return null;
    var i = 0, R = Math.PI / 180;
    var F = { sqrt: Math.sqrt, sin: function (x) { return Math.sin(x * R); }, cos: function (x) { return Math.cos(x * R); },
      tan: function (x) { return Math.tan(x * R); }, log: Math.log10, ln: Math.log, abs: Math.abs, exp: Math.exp };
    function peek() { return toks[i]; }
    function expr() { var v = term(); while (peek() === "+" || peek() === "-") { var o = toks[i++], r = term(); v = o === "+" ? v + r : v - r; } return v; }
    function term() { var v = power(); while (peek() === "*" || peek() === "/") { var o = toks[i++], r = power(); v = o === "*" ? v * r : v / r; } return v; }
    function power() { var v = unary(); if (peek() === "^") { i++; v = Math.pow(v, power()); } return v; }
    function unary() { if (peek() === "-") { i++; return -unary(); } if (peek() === "+") { i++; return unary(); } return post(); }
    function post() { var v = atom(); while (peek() === "%") { i++; v = v / 100; } return v; }
    function atom() {
      var t = toks[i++];
      if (t === undefined) throw 0;
      if (t === "(") { var v = expr(); if (toks[i] === ")") i++; return v; }
      if (/^[\d.]/.test(t)) return parseFloat(t);
      if (t === "pi") return Math.PI;
      if (t === "e") return Math.E;
      if (t === "ans") return ans || 0;
      if (F[t]) { var x = atom(); return F[t](x); }
      throw 0;
    }
    try {
      // close any brackets left open, as people often do
      var open = (s.match(/\(/g) || []).length - (s.match(/\)/g) || []).length;
      for (var k = 0; k < open; k++) toks.push(")");
      var v = expr();
      if (i !== toks.length || !isFinite(v)) return null;
      return v;
    } catch (e) { return null; }
  }
  function nice(v) {
    if (Math.abs(v) >= 1e15 || (Math.abs(v) < 1e-9 && v !== 0)) return v.toExponential(6).replace(/\.?0+e/, "e");
    var r = Math.round(v * 1e10) / 1e10;
    return r.toLocaleString("en-US", { maximumFractionDigits: 10 });
  }

  function calc(box) {
    var form = box.querySelector("form"), input = box.querySelector(".calc-in"), out = box.querySelector(".calc-res");
    var pad = box.querySelector(".calc-pad"), more = box.querySelector(".keys.more"), tg = box.querySelector(".more-tg");
    var ans = parseFloat((out.textContent || "").replace(/,/g, "")) || 0, done = /=\s*$/.test(input.value);
    pad.hidden = false;
    function preview() {
      var v = calcEval(input.value, ans);
      if (v !== null) out.textContent = nice(v);
      box.classList.toggle("pending", v === null && !!input.value.trim());
    }
    function equals() {
      var v = calcEval(input.value, ans);
      if (v === null) return false;
      ans = v; out.textContent = nice(v);
      input.value = input.value.replace(/=\s*$/, "").trim() + " ="; done = true;
      return true;
    }
    function put(k) {
      if (done) { input.value = /^[+\-×÷^%]/.test(k) ? "Ans" : ""; done = false; }
      input.value = input.value.replace(/=\s*$/, "") + k;
    }
    pad.addEventListener("click", function (ev) {
      var b = ev.target.closest("button[data-k]"); if (!b) return;
      var k = b.getAttribute("data-k");
      if (k === "clear") { input.value = ""; out.textContent = "0"; done = false; }
      else if (k === "back") { input.value = input.value.replace(/\s*=\s*$/, "").slice(0, -1); done = false; preview(); }
      else if (k === "equals") { if (!equals()) form.submit(); }
      else if (k === "ans") { put("Ans"); preview(); }
      else { put({ "*": "×", "/": "÷", "-": "−" }[k] || k); preview(); }
    });
    tg.addEventListener("click", function () {
      var open = more.hidden; more.hidden = !open; tg.setAttribute("aria-expanded", open ? "true" : "false");
      tg.textContent = open ? "Fewer functions" : "More functions";
    });
    input.addEventListener("input", function () { done = false; preview(); });
    form.addEventListener("submit", function (ev) { if (equals()) ev.preventDefault(); });  // can't work it out here? ask Wysp
    document.addEventListener("keydown", function (ev) {
      if (ev.target === input || ev.ctrlKey || ev.metaKey || ev.altKey || /INPUT|TEXTAREA|SELECT/.test((ev.target.tagName || ""))) return;
      var ae = document.activeElement;
      if (ae && ae !== document.body && !box.contains(ae)) return;
      if (/^[\d.+\-*/^()%]$/.test(ev.key)) { put({ "*": "×", "/": "÷", "-": "−" }[ev.key] || ev.key); preview(); ev.preventDefault(); }
      else if (ev.key === "Enter" || ev.key === "=") { equals(); ev.preventDefault(); }
      else if (ev.key === "Backspace") { input.value = input.value.replace(/\s*=\s*$/, "").slice(0, -1); done = false; preview(); ev.preventDefault(); }
    });
  }

  // ---- unit converter and currency: two linked boxes ----
  function num(s) { var v = parseFloat(String(s).replace(/,/g, "")); return isFinite(v) ? v : null; }
  function round(v, money) {
    if (money) return v.toFixed(2);
    var r = parseFloat(v.toPrecision(7));
    return String(Math.abs(r) >= 1e15 || (Math.abs(r) < 1e-6 && r) ? r.toExponential(4) : r);
  }
  function linked(box, convert, money) {
    var a = box.querySelector(".c-a"), b = box.querySelector(".c-b"), ua = box.querySelector(".u-a"), ub = box.querySelector(".u-b");
    var go = box.querySelector(".conv-go");
    if (go) go.hidden = true;
    function fwd() { var v = num(a.value); b.value = v === null ? "" : round(convert(v, ua.value, ub.value), money); }
    function back() { var v = num(b.value); a.value = v === null ? "" : round(convert(v, ub.value, ua.value), money); }
    a.addEventListener("input", fwd); b.addEventListener("input", back);
    ua.addEventListener("change", fwd); ub.addEventListener("change", fwd);
    box.querySelector("form").addEventListener("submit", function (ev) { ev.preventDefault(); fwd(); });
    return { fwd: fwd, a: a, b: b, ua: ua, ub: ub };
  }
  function conv(box) {
    var cat = JSON.parse(box.getAttribute("data-units") || "{}"), kind = box.getAttribute("data-kind");
    function factor(u) { var f = 1; (cat[kind] ? cat[kind].units : []).forEach(function (x) { if (x[0] === u) f = x[2]; }); return f; }
    function temp(v, x, y) {
      var k = x === "C" ? v + 273.15 : x === "F" ? (v - 32) * 5 / 9 + 273.15 : v;
      return y === "C" ? k - 273.15 : y === "F" ? (k - 273.15) * 9 / 5 + 32 : k;
    }
    var L = linked(box, function (v, x, y) { return kind === "temp" ? temp(v, x, y) : v * factor(x) / factor(y); });
    box.querySelector(".conv-kinds").addEventListener("click", function (ev) {
      var t = ev.target.closest("a[data-kind]"); if (!t || !cat[t.getAttribute("data-kind")]) return;
      ev.preventDefault();
      kind = t.getAttribute("data-kind");
      box.querySelectorAll(".conv-kinds a").forEach(function (x) { x.classList.toggle("on", x === t); x.removeAttribute("aria-current"); });
      t.setAttribute("aria-current", "true");
      [L.ua, L.ub].forEach(function (sel, j) {
        sel.innerHTML = "";
        cat[kind].units.forEach(function (u, n) { var o = document.createElement("option"); o.value = u[0]; o.textContent = u[1]; if (n === j) o.selected = true; sel.appendChild(o); });
      });
      L.a.value = "1"; L.fwd();
    });
  }
  function fx(box) {
    var r = JSON.parse(box.getAttribute("data-rates") || "{}");
    linked(box, function (v, x, y) { return v * (r[y] || 0) / (r[x] || 1); }, true);
  }

  // Translate (Wiktionary only): the server looks the words up; the chosen language is remembered on this device only.
  function trans(box) {
    var f = box.querySelector(".tr-form"), inp = f.querySelector(".tr-in"), sel = f.querySelector(".tr-lang"), out = box.querySelector(".tr-out"), n = 0;
    var saved = null;
    try { saved = localStorage.getItem("wysp-tl"); } catch (e) {}
    function go() {
      var w = inp.value.trim(), l = sel.value, my = ++n;
      try { localStorage.setItem("wysp-tl", l); } catch (e) {}
      if (!w) { inp.focus(); return; }
      box.classList.add("busy");
      fetch("/translate-part?w=" + encodeURIComponent(w) + "&l=" + encodeURIComponent(l), { credentials: "same-origin" })
        .then(function (r) { return r.text().then(function (t) { if (!r.ok && r.status !== 429) throw 0; return t; }); })
        .then(function (h) { if (my === n) out.innerHTML = h; })
        .catch(function () { if (my === n) out.innerHTML = '<p class="muted">Wiktionary didn\'t answer this time. Please try again in a moment.</p>'; })
        .then(function () { if (my === n) box.classList.remove("busy"); });
    }
    f.addEventListener("submit", function (ev) { ev.preventDefault(); go(); });
    sel.addEventListener("change", go);
    if (box.hasAttribute("data-auto")) {
      if (saved && saved !== sel.value && sel.querySelector('option[value="' + saved + '"]')) { sel.value = saved; if (inp.value.trim()) go(); }
      if (!inp.value) inp.focus();
    }
  }

  // ---- word counter: counts on this device; the text is never sent or saved ----
  function wc(box) {
    var inp = box.querySelector(".wc-in"), stats = box.querySelector(".wc-stats"), top = box.querySelector(".wc-top"), btns = box.querySelector(".t-btns");
    var STOP = " the and that with this from have were they their there what when which will would your about into than then them these those been being also just more most some such only other over very each because could should".split(" ");
    stats.hidden = false; btns.hidden = false;
    function set(k, v) { var el = box.querySelector('[data-k="' + k + '"]'); if (el) el.textContent = v; }
    function mins(n) { if (!n) return "0 min"; var s = Math.round(n * 60); return s < 60 ? s + " sec" : Math.round(n) + " min"; }
    function count() {
      var t = inp.value, words = (t.match(/[\wÀ-ɏЀ-ӿ'’-]+/g) || []).filter(function (w) { return /[\wÀ-ɏЀ-ӿ]/.test(w); });
      set("words", words.length.toLocaleString()); set("chars", t.length.toLocaleString());
      set("nospace", t.replace(/\s/g, "").length.toLocaleString());
      set("sentences", t.trim().split(/[.!?]+(?:\s|$)/).filter(function (s) { return /\w/.test(s); }).length.toLocaleString());
      set("paragraphs", t.trim().split(/\n\s*\n/).filter(function (p) { return p.trim(); }).length.toLocaleString());
      set("read", mins(words.length / 200)); set("speak", mins(words.length / 130));
      var freq = {};
      words.forEach(function (w) { w = w.toLowerCase().replace(/^['’-]+|['’-]+$/g, ""); if (w.length > 3 && STOP.indexOf(w) < 0) freq[w] = (freq[w] || 0) + 1; });
      var most = Object.keys(freq).filter(function (w) { return freq[w] > 1; }).sort(function (a, b) { return freq[b] - freq[a]; }).slice(0, 6);
      top.hidden = !most.length;
      top.textContent = most.length ? "Most used: " + most.map(function (w) { return w + " (" + freq[w] + ")"; }).join(", ") : "";
    }
    inp.addEventListener("input", count);
    btns.addEventListener("click", function (ev) { if (ev.target.closest('[data-act="clear"]')) { inp.value = ""; count(); inp.focus(); } });
    count();
  }

  // ---- random picker: names stay on this device; kept in localStorage only if "Remember" is ticked ----
  function picker(box) {
    var inp = box.querySelector(".pk-in"), out = box.querySelector(".pk-out"), list = box.querySelector(".pk-list"), left = box.querySelector(".pk-left");
    var norep = box.querySelector(".pk-norepeat"), keep = box.querySelector(".pk-keep"), size = box.querySelector(".pk-n");
    var KEY = "wysp-picker", used = [];
    box.querySelector(".pk-opts").hidden = false; box.querySelector(".t-btns").hidden = false;
    try { var saved = localStorage.getItem(KEY); if (saved) { inp.value = saved; keep.checked = true; } } catch (e) {}
    function names() {
      var seen = {};
      return inp.value.split(inp.value.indexOf("\n") >= 0 ? /\n/ : /,/).map(function (s) { return s.trim(); })
        .filter(function (s) { if (!s || seen[s.toLowerCase()]) return false; seen[s.toLowerCase()] = 1; return true; });
    }
    function rnd(n) {
      if (window.crypto && crypto.getRandomValues) { var a = new Uint32Array(1), lim = Math.floor(4294967296 / n) * n; do { crypto.getRandomValues(a); } while (a[0] >= lim); return a[0] % n; }
      return Math.floor(Math.random() * n);
    }
    function shuffled(arr) { arr = arr.slice(); for (var i = arr.length - 1; i > 0; i--) { var j = rnd(i + 1), t = arr[i]; arr[i] = arr[j]; arr[j] = t; } return arr; }
    function save() { try { if (keep.checked) localStorage.setItem(KEY, inp.value); else localStorage.removeItem(KEY); } catch (e) {} }
    function note() {
      var all = names(), rest = all.filter(function (n) { return used.indexOf(n) < 0; });
      left.textContent = norep.checked && used.length ? rest.length + " of " + all.length + " not picked yet" + (rest.length ? "" : ". Everyone has had a turn; the next pick starts over.") : "";
    }
    function show(html) { list.innerHTML = ""; if (html) list.appendChild(html); }
    box.querySelector(".t-btns").addEventListener("click", function (ev) {
      var b = ev.target.closest("button"); if (!b) return;
      var act = b.getAttribute("data-act"), all = names();
      if (act === "reset") { used = []; out.textContent = ""; show(null); note(); return; }
      if (!all.length) { out.textContent = ""; left.textContent = "Type some names or choices first."; inp.focus(); return; }
      if (act === "pick") {
        var pool = norep.checked ? all.filter(function (n) { return used.indexOf(n) < 0; }) : all;
        if (!pool.length) { used = []; pool = all; }
        var pick = pool[rnd(pool.length)];
        if (norep.checked) used.push(pick);
        out.textContent = pick; show(null);
        box.classList.remove("flash"); void box.offsetWidth; box.classList.add("flash");
      }
      if (act === "shuffle" || act === "groups") {
        var order = shuffled(all), ol = document.createElement(act === "shuffle" ? "ol" : "div");
        out.textContent = "";
        if (act === "shuffle") {
          ol.className = "pk-order";
          order.forEach(function (n) { var li = document.createElement("li"); li.textContent = n; ol.appendChild(li); });
        } else {
          var per = parseInt(size.value, 10) || 3, count = Math.max(1, Math.ceil(order.length / per)), groups = [];
          for (var g = 0; g < count; g++) groups.push([]);
          order.forEach(function (n, i) { groups[i % count].push(n); });
          ol.className = "pk-groups";
          groups.forEach(function (grp, i) {
            var d = document.createElement("div"), h = document.createElement("p");
            h.className = "pk-gh"; h.textContent = "Group " + (i + 1); d.appendChild(h);
            var p = document.createElement("p"); p.textContent = grp.join(", "); d.appendChild(p); ol.appendChild(d);
          });
        }
        show(ol);
      }
      note();
    });
    inp.addEventListener("input", function () { used = used.filter(function (n) { return names().indexOf(n) >= 0; }); save(); note(); });
    keep.addEventListener("change", save);
    norep.addEventListener("change", function () { used = []; note(); });
  }

  // ---- world clock: added cities are kept in localStorage only ----
  function wclock(box) {
    var ul = box.querySelector(".wcl-list"), form = box.querySelector(".wcl-form"), inp = form.querySelector("input"), reset = box.querySelector(".wcl-reset");
    var KEY = "wysp-clocks", opts = {};
    box.querySelectorAll("datalist option").forEach(function (o) { opts[o.value.toLowerCase()] = [o.value, o.getAttribute("data-tz")]; });
    var mine = ul.querySelector("li"), defaults = [].slice.call(ul.querySelectorAll("li")).slice(1).map(function (li) {
      return [li.querySelector(".wcl-city").textContent, li.getAttribute("data-tz")]; });
    function offset(tz) {
      var d = new Date(); d.setSeconds(0, 0);
      try { return (new Date(d.toLocaleString("en-US", { timeZone: tz })) - new Date(d.toLocaleString("en-US"))) / 3600000; } catch (e) { return null; }
    }
    function words(h) {
      if (h === null) return "";
      if (Math.abs(h) < 0.01) return "same time";
      var a = Math.abs(h), whole = Math.floor(a), m = Math.round((a - whole) * 60);
      return (m ? whole + " hours " + m + " minutes" : whole + " hour" + (whole === 1 ? "" : "s")) + (h > 0 ? " ahead" : " behind");
    }
    function row(name, tz) {
      var li = document.createElement("li"); li.setAttribute("data-tz", tz);
      li.innerHTML = '<span class="wcl-city"></span><b class="wcl-time"></b><span class="wcl-note"></span><button type="button" class="wcl-x">×</button>';
      li.querySelector(".wcl-city").textContent = name; li.querySelector(".wcl-time").setAttribute("data-clock", tz);
      li.querySelector(".wcl-x").setAttribute("aria-label", "Remove " + name);
      return li;
    }
    function current() { return [].slice.call(ul.querySelectorAll("li")).slice(1).map(function (li) { return [li.querySelector(".wcl-city").textContent, li.getAttribute("data-tz")]; }); }
    function draw() {
      ul.querySelectorAll("li").forEach(function (li, i) {
        var tz = li.getAttribute("data-tz"), t = li.querySelector(".wcl-time"), n = li.querySelector(".wcl-note");
        try {
          t.textContent = new Date().toLocaleTimeString("en-US", { timeZone: tz, hour: "numeric", minute: "2-digit" });
          var day = new Date().toLocaleDateString("en-US", { timeZone: tz, weekday: "short" });
          n.textContent = day + " · " + (i === 0 ? "your time" : words(offset(tz)));
        } catch (e) {}
      });
    }
    function save(list) { try { localStorage.setItem(KEY, JSON.stringify(list)); } catch (e) {} reset.hidden = false; }
    function build(list) {
      while (ul.children.length > 1) ul.removeChild(ul.lastChild);
      list.forEach(function (c) { ul.appendChild(row(c[0], c[1])); });
      draw();
    }
    // "Your time" follows this browser's own clock.
    try { var here = Intl.DateTimeFormat().resolvedOptions().timeZone; if (here) mine.setAttribute("data-tz", here), mine.querySelector(".wcl-time").setAttribute("data-clock", here); } catch (e) {}
    ul.querySelectorAll(".wcl-x").forEach(function (b) { b.hidden = false; });
    try { var saved = JSON.parse(localStorage.getItem(KEY) || "null"); if (saved && saved.length !== undefined) { build(saved); reset.hidden = false; } } catch (e) {}
    draw(); setInterval(draw, 15000);
    ul.addEventListener("click", function (ev) {
      var b = ev.target.closest(".wcl-x"); if (!b) return;
      ul.removeChild(b.closest("li")); save(current());
    });
    form.addEventListener("submit", function (ev) {
      var hit = opts[inp.value.trim().toLowerCase()];
      if (!hit) return;                 // anything else becomes a "time in ..." search
      ev.preventDefault();
      var list = current().filter(function (c) { return c[0] !== hit[0]; }); list.push(hit);
      build(list); save(list); inp.value = "";
    });
    reset.addEventListener("click", function (ev) { ev.preventDefault(); try { localStorage.removeItem(KEY); } catch (e) {} build(defaults); reset.hidden = true; });
  }

  // ---- periodic table: tap an element for its facts (the links still work without JavaScript) ----
  function ptable(box) {
    var info = box.querySelector(".pt-info"), on = null;
    box.querySelector(".pt-grid").addEventListener("click", function (ev) {
      var a = ev.target.closest("a.el"); if (!a || ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
      ev.preventDefault();
      if (on) on.classList.remove("on");
      on = a; a.classList.add("on");
      var g = function (k) { return a.getAttribute("data-" + k) || ""; };
      info.innerHTML = '<span class="el big"><small></small><b></b><span></span></span><div><p class="a-word"></p><p class="pt-facts"></p><p class="small"><a class="pt-more">All facts</a> · <a class="pt-wiki" rel="noopener noreferrer">Wikipedia</a></p></div>';
      info.querySelector(".el").className = "el big " + [].filter.call(a.classList, function (c) { return c.indexOf("k-") === 0; }).join(" ");
      info.querySelector("small").textContent = g("n"); info.querySelector("b").textContent = a.querySelector("b").textContent;
      info.querySelector(".el span").textContent = g("name"); info.querySelector(".a-word").textContent = g("name");
      info.querySelector(".pt-facts").textContent = "Atomic number " + g("n") + " · " + (g("m") ? "mass " + g("m") : "too short-lived to weigh") + " · " + g("c") + " · " + (g("s") === "unknown" ? "state not known" : g("s") + " at room temperature");
      info.querySelector(".pt-more").href = a.getAttribute("href"); info.querySelector(".pt-wiki").href = g("w");
      info.hidden = false;
    });
  }

  // ---- dice and coin for the offline corner: rolled on this device ----
  function chance(box) {
    var out = box.querySelector(".ch-out"), sum = box.querySelector(".ch-sum"), btns = box.querySelector(".t-btns");
    var FACES = "⚀⚁⚂⚃⚄⚅";
    btns.hidden = false;
    function rnd(n) {
      if (window.crypto && crypto.getRandomValues) { var a = new Uint32Array(1), lim = Math.floor(4294967296 / n) * n; do { crypto.getRandomValues(a); } while (a[0] >= lim); return a[0] % n; }
      return Math.floor(Math.random() * n);
    }
    btns.addEventListener("click", function (ev) {
      var b = ev.target.closest("button"); if (!b) return;
      if (b.getAttribute("data-act") === "coin") { out.textContent = "🪙 " + (rnd(2) ? "Heads" : "Tails"); sum.textContent = ""; return; }
      var n = parseInt(box.querySelector(".ch-n").value, 10) || 1, s = parseInt(box.querySelector(".ch-s").value, 10) || 6, rolls = [];
      for (var i = 0; i < n; i++) rolls.push(rnd(s) + 1);
      out.textContent = rolls.map(function (r) { return s === 6 ? FACES.charAt(r - 1) : r; }).join(" ");
      var total = rolls.reduce(function (a, b) { return a + b; }, 0);
      sum.textContent = n > 1 ? "Total: " + total + " (" + rolls.join(" + ") + ")" : "You rolled " + total + ".";
    });
  }

  function ready() {
    document.querySelectorAll('[data-tool="trans"]').forEach(trans);
    document.querySelectorAll('[data-tool="calc"]').forEach(calc);
    document.querySelectorAll('[data-tool="conv"]').forEach(conv);
    document.querySelectorAll('[data-tool="fx"]').forEach(fx);
    document.querySelectorAll('[data-tool="timer"]').forEach(timer);
    document.querySelectorAll('[data-tool="stopwatch"]').forEach(stopwatch);
    document.querySelectorAll('[data-tool="tip"]').forEach(tip);
    document.querySelectorAll('[data-tool="color"]').forEach(color);
    document.querySelectorAll('[data-tool="wc"]').forEach(wc);
    document.querySelectorAll('[data-tool="picker"]').forEach(picker);
    document.querySelectorAll('[data-tool="wclock"]').forEach(wclock);
    document.querySelectorAll('[data-tool="ptable"]').forEach(ptable);
    document.querySelectorAll('[data-tool="chance"]').forEach(chance);
    document.querySelectorAll(".swatch[data-hex]").forEach(function (s) { s.style.background = s.getAttribute("data-hex"); });
    clocks();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ready); else ready();
})();
