// Wysp's offline corner: the bookshelf reader and the Spark Catcher game.
// Everything runs on this device. Your reading place and best score stay in this browser only.
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };

  function load(name, dflt) { try { var v = JSON.parse(localStorage.getItem(name)); return v == null ? dflt : v; } catch (e) { return dflt; } }
  function save(name, v) { try { localStorage.setItem(name, JSON.stringify(v)); } catch (e) {} }

  // ---------------------------------------------------------------- status
  function status() {
    var st = $("off-status"), retry = $("off-retry");
    if (!st) return;
    var away = location.pathname !== "/offline";
    function draw() {
      if (navigator.onLine === false || away) {
        var q = new URLSearchParams(location.search).get("q");
        st.textContent = "You're offline right now, so Wysp is showing the copy kept on your device." +
          (q ? " Your search for “" + q.slice(0, 80) + "” will work once you're back online." : "") +
          " Read a book or play a round while you wait.";
        st.className = "off-status away";
        retry.hidden = false;
      }
    }
    draw();
    $("off-reload").addEventListener("click", function () { location.reload(); });
    window.addEventListener("offline", draw);
    window.addEventListener("online", function () {
      if (away) { st.textContent = "You're back online. "; var b = document.createElement("button"); b.type = "button"; b.textContent = "Go back to your page"; b.addEventListener("click", function () { location.reload(); }); st.appendChild(b); retry.hidden = true; }
      else { st.textContent = "You're back online."; retry.hidden = true; }
    });
  }

  // ---------------------------------------------------------------- tools
  // One tool shows at a time. The last one used is remembered on this device. A search made with
  // no connection lands here, and opens the matching tool ("timer", "word count", "roll a die").
  function tools() {
    var card = $("off-tools"); if (!card) return;
    var btns = [].slice.call(card.querySelectorAll(".off-tools-nav button"));
    function open(k, scroll) {
      btns.forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-k") === k ? "true" : "false"); });
      card.querySelectorAll(".off-tool").forEach(function (p) { p.hidden = p.getAttribute("data-k") !== k; });
      try { localStorage.setItem("wysp-offtool", k); } catch (e) {}
      if (scroll) card.scrollIntoView({ block: "start" });
    }
    card.querySelector(".off-tools-nav").addEventListener("click", function (ev) {
      var b = ev.target.closest("button"); if (b) open(b.getAttribute("data-k"));
    });
    var q = (new URLSearchParams(location.search).get("q") || "").toLowerCase(), hit = null;
    if (q && location.pathname !== "/offline") {
      var words = q.split(/[^a-z0-9]+/);
      btns.forEach(function (b) {
        if (!hit && b.getAttribute("data-w").split(" ").some(function (w) { return words.indexOf(w) >= 0; })) hit = b.getAttribute("data-k");
      });
    }
    var last = null; try { last = localStorage.getItem("wysp-offtool"); } catch (e) {}
    if (!card.querySelector('.off-tool[data-k="' + last + '"]')) last = btns.length ? btns[0].getAttribute("data-k") : null;
    if (hit || last) open(hit || last, !!hit);
  }

  // ---------------------------------------------------------------- reader
  // A book opens on its contents. Chapters come from the book's own headings, so every word
  // shown is the book's. Your place stays in this browser only.
  var books = null, book = null, secs = [], ci = 0, pages = [], at = 0, marks = load("wysp-shelf", {});
  var HEAD = /^(chapter|stave|letter|book|part|fable|story)\s+([ivxlc]+|\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|first|second|third|fourth|fifth|last)\b[.:]?/i;
  var ROMAN = /^[IVXLC]+\.?$/;
  var SMALL = /^(a|an|and|the|of|in|on|at|to|for|or|by|with|from|into|under)$/;

  function tidy(t) {
    t = t.replace(/\s+/g, " ").trim().replace(/[.:]$/, "");
    if (/[a-z]/.test(t) || !/[A-Z]/.test(t)) return t;
    // An ALL CAPS heading is shown in title case. The words stay the book's own.
    return t.toLowerCase().split(" ").map(function (w, i) {
      return i && SMALL.test(w) ? w : w.replace(/^([^a-z]*)([a-z])/, function (m, a, b) { return a + b.toUpperCase(); });
    }).join(" ").replace(/\b(i|ii|iii|iv|v|vi|vii|viii|ix|x|xi|xii)\b/gi, function (m) { return m.toUpperCase(); });
  }

  function headKind(t, pass) {
    if (t.indexOf("## ") === 0) return 1;
    if (t.length > 110) return 0;
    var lines = t.split("\n"), f = lines[0].trim();
    if (lines.length > 3) return 0;
    if (HEAD.test(f) || ROMAN.test(f)) return 1;
    if (pass >= 2 && lines.length <= 2 && f.length <= 70 && f.replace(/[^A-Za-z]/g, "").length >= 4 && f === f.toUpperCase() && !/[,;]$/.test(f)) return 2;
    if (pass >= 3 && lines.length === 1 && f.length <= 70 && /^[A-Z]/.test(f) && !/[.,;:!?"'”’)\]]$/.test(f) && f.split(" ").length <= 10) return 3;
    return 0;
  }

  function sectionOf(t) {
    if (t.indexOf("## ") === 0) return { title: t.slice(3), label: "" };
    var lines = t.split("\n").map(function (x) { return x.trim(); }), f = lines[0], m = HEAD.exec(f);
    if (lines.length > 1) return { label: tidy(f), title: tidy(lines.slice(1).join(" ")) };
    if (m && f.length > m[0].length + 2) return { label: tidy(m[0]), title: tidy(f.slice(m[0].length).replace(/^[\s.:—-]+/, "")) };
    if (ROMAN.test(f)) return { label: "", title: "Part " + f.replace(".", "") };
    return { label: "", title: tidy(f) };
  }

  function chapters(b) {
    var P = b.paras, best = [];
    for (var pass = 1; pass <= 3 && best.length < 2; pass++) {
      var cand = [];
      for (var i = 0; i < P.length; i++) if (headKind(P[i], pass)) cand.push(i);
      var keep = [];
      cand.forEach(function (c, k) {
        var min = P[c].indexOf("## ") === 0 ? 40 : pass === 3 ? 120 : 400;
        var end = k + 1 < cand.length ? cand[k + 1] : P.length, n = 0;
        for (var j = c + 1; j < end; j++) n += P[j].length;
        if (n >= min) keep.push(c);
      });
      if (pass === 3 && keep.length < 10) keep = [];
      best = keep;
    }
    var out = [];
    if (best.length < 2) return [{ s: -1, e: P.length, title: b.title, label: "", whole: true }];
    var front = 0;
    for (var j = 0; j < best[0]; j++) front += P[j].length;
    if (front > 1500) out.push({ s: -1, e: best[0], title: "Opening pages", label: "", open: true });
    best.forEach(function (c, k) {
      var x = sectionOf(P[c]);
      out.push({ s: c, e: k + 1 < best.length ? best[k + 1] : P.length, title: x.title || x.label, label: x.title ? x.label : "" });
    });
    // A short front (title page, the book's own contents list) is skipped: the list above replaces it.
    return out;
  }
  function bodyStart(sec) { return sec.s + 1; }
  function noun(n) { var w = /poems/i.test(book.title) ? "poem" : /fairy|fables/i.test(book.title) ? "story" : "chapter"; return n === 1 ? w : w === "story" ? "stories" : w + "s"; }
  function count() { return secs.filter(function (s) { return !s.open; }).length; }
  function num(i) { return secs[0].open ? i : i + 1; }
  function chars(sec) { var n = 0; for (var i = Math.max(0, sec.s); i < sec.e; i++) n += book.paras[i].length; return n; }
  function minutes(n) { return Math.max(1, Math.round(n / 1100)); }

  // Pages are a fixed size: the page box is sized to the window (leaving room for the
  // page-turn buttons), and each page holds
  // as many whole paragraphs as fit in it, measured with the same font. A paragraph taller than the
  // box gets a page of its own and scrolls inside it. Turning pages never changes the box's size.
  function pageHeight() { return Math.round(Math.max(300, Math.min(760, window.innerHeight - (window.innerWidth < 640 ? 390 : 340)))); }
  function measurer() {
    var m = $("rd-measure"), r = $("reader");
    if (!m) { m = document.createElement("div"); m.id = "rd-measure"; m.className = "reader-text rd-measure"; m.setAttribute("aria-hidden", "true"); r.appendChild(m); }
    m.style.width = r.clientWidth + "px"; m.textContent = "";
    return r.clientWidth > 100 ? m : null;
  }
  // Long paragraphs are cut at sentence ends into pieces, so a page can end partway through one
  // instead of leaving the rest of the page empty. Pieces on the same page join back into one paragraph.
  function splitLong(b) {
    if (b.cont) return;
    var out = [], cont = [], map = [];
    b.paras.forEach(function (t, i) {
      map[i] = out.length;
      if (t.length <= 600 || t.indexOf("\n") >= 0 || t.indexOf("## ") === 0) { out.push(t); cont.push(false); return; }
      var parts = t.match(/[^.!?]+(?:[.!?]+["'”’)\]]*\s*|$)/g) || [t], cur = "", first = true;
      if (parts.join("") !== t) parts = [t];       // anything odd stays whole
      parts.forEach(function (sn) {
        if (cur && cur.length + sn.length > 450) { out.push(cur.trim()); cont.push(!first); first = false; cur = ""; }
        cur += sn;
      });
      if (cur.trim()) { out.push(cur.trim()); cont.push(!first); }
    });
    map[b.paras.length] = out.length;
    b.paras = out; b.cont = cont;
    // Places saved before pieces existed move to the same paragraph's new number, once.
    if (marks[b.key + "@"] !== 2) {
      if (typeof marks[b.key] === "number" && map[marks[b.key]] != null) marks[b.key] = map[marks[b.key]];
      if (Array.isArray(marks[b.key + "~"])) marks[b.key + "~"] = marks[b.key + "~"].map(function (x) { return x >= 0 && map[x] != null ? map[x] : x; });
      marks[b.key + "@"] = 2; save("wysp-shelf", marks);
    }
  }
  function addPara(box, i) {
    var last = box.lastChild, t = book.paras[i];
    if (book.cont && book.cont[i] && last && last.tagName === "P") { last.appendChild(document.createTextNode(" " + t)); return; }
    box.appendChild(para(t));
  }

  function paginate(from, to) {
    var m = measurer(), H = pageHeight();
    if (!m) return paginateChars(from, to);
    var out = [], start = from;
    for (var i = from; i < to; i++) {
      var t = book.paras[i];
      if (i > start && t.indexOf("## ") === 0 && secs[ci].whole) { out.push([start, i]); start = i; m.textContent = ""; }
      addPara(m, i);
      if (i > start && m.scrollHeight > H) { out.push([start, i]); start = i; m.textContent = ""; addPara(m, i); }
    }
    m.textContent = "";
    if (to > start || !out.length) out.push([start, to]);
    return out;
  }

  function paginateChars(from, to) {
    var out = [], start = from, n = 0, budget = window.innerWidth < 640 ? 1100 : 1700;
    for (var i = from; i < to; i++) {
      var len = book.paras[i].length + 80;
      if (n > 0 && (n + len > budget || (book.paras[i].indexOf("## ") === 0 && secs[ci].whole))) { out.push([start, i]); start = i; n = 0; }
      n += len;
    }
    if (to > start || !out.length) out.push([start, to]);
    return out;
  }

  function para(t) {
    var el;
    if (t.indexOf("## ") === 0) { el = document.createElement("h3"); el.textContent = t.slice(3); return el; }
    el = document.createElement("p");
    if (t.indexOf("— ") === 0) el.className = "muted";
    if (t.indexOf("\n") >= 0) {
      el.className = "verse";
      t.split("\n").forEach(function (line, i) { if (i) el.appendChild(document.createElement("br")); el.appendChild(document.createTextNode(line)); });
    } else { el.textContent = t; }
    return el;
  }

  function secAt(p) { var k = 0; secs.forEach(function (s, i) { if (Math.max(0, s.s) <= p) k = i; }); return k; }
  function doneList() { var d = marks[book.key + "~"]; return Array.isArray(d) ? d : []; }
  function done(sec) { return doneList().indexOf(sec.s) >= 0; }

  function progress(endPara) {
    var bar = $("rd-prog"), total = 0, upto = 0;
    book.paras.forEach(function (t, i) { total += t.length; if (i < endPara) upto += t.length; });
    bar.textContent = "";
    var fill = document.createElement("i"); fill.style.width = (total ? Math.min(100, upto / total * 100) : 0).toFixed(1) + "%"; bar.appendChild(fill);
    if (secs.length > 1 && secs.length <= 40) {
      var acc = 0;
      secs.forEach(function (s, i) { if (i) { var b = document.createElement("b"); b.style.left = (acc / total * 100).toFixed(2) + "%"; bar.appendChild(b); } acc += chars(s); });
    }
    bar.setAttribute("aria-label", Math.round(total ? upto / total * 100 : 0) + "% of the book");
  }

  function show(which) {
    $("rd-contents").hidden = which !== "toc"; $("rd-page").hidden = which !== "page";
    $("rd-toc").hidden = which === "toc" || secs.length < 2;
  }

  function contents() {
    var mark = marks[book.key], k = mark == null ? -1 : secAt(mark), total = 0;
    secs.forEach(function (s) { total += chars(s); });
    var mins = minutes(total);
    $("rd-where").textContent = count() + " " + noun(2) + " · about " + (mins >= 90 ? Math.round(mins / 60) + " hours" : mins + " min");
    $("rd-title").textContent = book.title; $("rd-author").textContent = book.author + " · public domain";
    var go = $("rd-go");
    if (k >= 0) {
      var pg = 0, ps = pagesFor(k); ps.forEach(function (p, i) { if (p[0] <= mark) pg = i; });
      go.textContent = "Keep reading: " + (secs[k].label || secs[k].title) + (ps.length > 1 ? ", page " + (pg + 1) : "") + " →";
      go.setAttribute("data-ch", k);
    } else { go.textContent = "Start reading →"; go.setAttribute("data-ch", 0); }
    $("rd-or").textContent = "or pick one below";
    var ul = $("rd-list"); ul.textContent = "";
    secs.forEach(function (s, i) {
      var li = document.createElement("li"), a = document.createElement("a"), st = document.createElement("span");
      a.href = "#read-" + book.key + "-" + (i + 1); a.className = "t";
      a.textContent = s.label && s.title && s.label !== s.title ? s.title : (s.title || s.label);
      li.setAttribute("data-n", i + 1); li.setAttribute("data-c", s.open ? "·" : num(i)); li.appendChild(a); st.className = "st";
      if (done(s) && i !== k) { li.className = "done"; st.textContent = "Read"; }
      else if (i === k) {
        li.className = "now"; var ps = pagesFor(i), pg = 0; ps.forEach(function (p, j) { if (p[0] <= mark) pg = j; });
        var mini = document.createElement("span"), f = document.createElement("i"); mini.className = "mini"; f.style.width = Math.round((pg + 1) / ps.length * 100) + "%"; mini.appendChild(f); li.appendChild(mini);
        st.textContent = "Page " + (pg + 1) + " of " + ps.length;
      } else st.textContent = minutes(chars(s)) + " min";
      li.appendChild(st); ul.appendChild(li);
    });
    var many = secs.length > 20;
    $("rd-findp").hidden = !many; $("rd-find").value = "";
    $("rd-find").placeholder = /fable/i.test(book.title) ? "Find a fable" : "Find a chapter or story";
    progress(mark == null ? 0 : mark);
    show("toc");
  }

  function pagesFor(k) { var keep = ci; ci = k; var p = paginate(bodyStart(secs[k]), secs[k].e); ci = keep; return p; }

  function draw() {
    var box = $("rd-text"), pg = pages[at], sec = secs[ci], last = at === pages.length - 1;
    box.textContent = ""; box.style.height = pageHeight() + "px"; box.scrollTop = 0;
    for (var i = pg[0]; i < pg[1]; i++) addPara(box, i);
    $("rd-chl").textContent = sec.whole ? book.author : book.title + (sec.label ? " · " + sec.label : "");
    $("rd-cht").textContent = sec.whole ? book.title : sec.title;
    $("rd-where").textContent = secs.length > 1 && !sec.open ? noun(1).replace(/^./, function (c) { return c.toUpperCase(); }) + " " + num(ci) + " of " + count() : "";
    $("rd-pg").textContent = pages.length > 1 ? "Page " + (at + 1) + " of " + pages.length + (secs.length > 1 ? " in this " + noun(1) : "") : "";
    $("rd-prev").disabled = at === 0 && ci === 0;
    $("rd-prev").textContent = at === 0 && ci > 0 ? "← Previous" : "← Back a page";
    $("rd-next").hidden = last && ci === secs.length - 1;
    $("rd-next").textContent = last ? "Next →" : "Next page →";
    var nx = $("rd-nextch");
    if (last && ci < secs.length - 1) {
      nx.hidden = false; nx.href = "#read-" + book.key + "-" + (ci + 2);
      $("rd-nextl").textContent = "Next"; $("rd-nextt").textContent = (secs[ci + 1].label && secs[ci + 1].label !== secs[ci + 1].title ? secs[ci + 1].label + ". " : "") + secs[ci + 1].title;
    } else if (last) {
      nx.hidden = false; nx.href = "/offline"; $("rd-nextl").textContent = "The end"; $("rd-nextt").textContent = "Back to the bookshelf";
    } else nx.hidden = true;
    marks[book.key] = pg[0]; marks.last = book.key;
    if (last && !done(sec)) marks[book.key + "~"] = doneList().concat([sec.s]);
    save("wysp-shelf", marks);
    progress(pg[1]);
    show("page");
  }

  function openBook(key) {
    var b = books && books.filter(function (x) { return x.key === key; })[0];
    if (!b) return false;
    if (book !== b) { book = b; splitLong(b); secs = chapters(b); }
    document.querySelector(".off-grid").hidden = true; document.querySelector(".off-head").hidden = true; $("reader").hidden = false;
    pause();
    return true;
  }

  function openChapter(k, page) {
    ci = Math.max(0, Math.min(secs.length - 1, k));
    pages = paginate(bodyStart(secs[ci]), secs[ci].e);
    var mark = marks[book.key];
    at = page === "last" ? pages.length - 1 : 0;
    if (page == null && mark != null && secAt(mark) === ci) pages.forEach(function (p, i) { if (p[0] <= mark) at = i; });
    draw();
  }

  function setHash(h) { if (location.hash !== h) history.replaceState(null, "", h); }

  function close() {
    $("reader").hidden = true; document.querySelector(".off-grid").hidden = false; document.querySelector(".off-head").hidden = false; book = null;
    shelfNote();
  }

  function shelfNote() {
    var last = marks.last && books && books.filter(function (x) { return x.key === marks.last; })[0], pick = document.querySelector(".pick");
    if (!last || !pick) return;
    var keep = [book, secs]; book = last; secs = chapters(last);
    var k = secAt(marks[last.key] || 0), label = secs.length > 1 ? (secs[k].label || secs[k].title) : "";
    pick.textContent = "Keep reading: ";
    var a = document.createElement("a"); a.href = "#read-" + last.key + "-" + (k + 1); a.textContent = last.title; a.setAttribute("data-key", last.key);
    pick.appendChild(a); if (label) pick.appendChild(document.createTextNode(" (" + label + ")"));
    book = keep[0]; secs = keep[1];
  }

  function route() {
    var m = /^#read-([a-z][a-z0-9]*)(?:-(\d+))?$/.exec(location.hash);
    if (!m) { if (book) close(); return; }
    if (!openBook(m[1])) return;
    if (m[2]) openChapter(parseInt(m[2], 10) - 1);
    else if (secs.length < 2) openChapter(0);
    else contents();
    var f = m[2] || secs.length < 2 ? $("rd-cht") : $("rd-title");
    f.setAttribute("tabindex", "-1"); f.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }

  function turn(d) {
    if (!book || $("rd-page").hidden) return;
    if (d > 0) {
      if (at < pages.length - 1) { at++; draw(); }
      else if (ci < secs.length - 1) { openChapter(ci + 1, 0); setHash("#read-" + book.key + "-" + (ci + 1)); }
      else return;
    } else {
      if (at > 0) { at--; draw(); }
      else if (ci > 0) { openChapter(ci - 1, "last"); setHash("#read-" + book.key + "-" + (ci + 1)); }
      else return;
    }
    window.scrollTo(0, 0);
  }

  // Books saved from Today on Wysp (/today): their text sits in this browser's "wysp-saved" cache,
  // listed in localStorage "wysp-saved-books". Nothing about them is sent anywhere.
  var SAVED = "wysp-saved";
  function savedBooks() {
    var list = load("wysp-saved-books", []);
    if (!Array.isArray(list) || !list.length || !window.caches) return Promise.resolve([]);
    return caches.open(SAVED).then(function (c) {
      return Promise.all(list.map(function (s) {
        return c.match("/today/book/" + s.gid + ".json").then(function (r) { return r ? r.json() : null; }).then(function (d) {
          return d && d.paras ? { key: "g" + s.gid, gid: s.gid, title: d.title || s.title, author: d.author || s.author, blurb: d.blurb || s.blurb, paras: d.paras, saved: true } : null;
        }).catch(function () { return null; });
      }));
    }).then(function (bs) { return bs.filter(Boolean); }).catch(function () { return []; });
  }
  function unsave(gid) {
    save("wysp-saved-books", load("wysp-saved-books", []).filter(function (s) { return s.gid !== gid; }));
    return window.caches ? caches.open(SAVED).then(function (c) { return c.delete("/today/book/" + gid + ".json"); }).catch(function () {}) : Promise.resolve();
  }

  // Guides saved from Skills & Trades (/skills): the publisher's own PDF sits in this browser's
  // "wysp-saved" cache, listed in localStorage "wysp-saved-files". The offline helper (sw.js) opens
  // them from that cache, so they work with no connection.
  function guides() {
    var list = load("wysp-saved-files", []), card = document.querySelector(".shelf-card");
    if (!Array.isArray(list) || !list.length || !card || !window.caches) return;
    caches.open(SAVED).then(function (c) {
      return Promise.all(list.map(function (g) { return c.match("/skills/file/" + g.id + ".pdf").then(function (m) { return m ? g : null; }); }));
    }).then(function (have) {
      have = have.filter(Boolean);
      if (!have.length) return;
      var sec = document.createElement("section"), h = document.createElement("h2"), ul = document.createElement("ul"), p = document.createElement("p");
      sec.className = "guides-card card"; sec.id = "guides"; sec.setAttribute("aria-labelledby", "gd-h");
      h.id = "gd-h"; h.textContent = "Saved guides"; ul.className = "guides";
      have.forEach(function (g) {
        var li = document.createElement("li"), a = document.createElement("a"), by = document.createElement("span"), x = document.createElement("button");
        a.href = "/skills/file/" + g.id + ".pdf"; a.textContent = g.title; by.className = "muted small"; by.textContent = g.by || "";
        x.type = "button"; x.className = "saved-x"; x.textContent = "\u00d7"; x.title = "Remove from this device"; x.setAttribute("aria-label", "Remove " + g.title + " from this device");
        x.addEventListener("click", function () {
          save("wysp-saved-files", load("wysp-saved-files", []).filter(function (s) { return s.id !== g.id; }));
          caches.open(SAVED).then(function (c) { return c.delete("/skills/file/" + g.id + ".pdf"); }).catch(function () {});
          li.remove(); if (!ul.children.length) sec.remove();
        });
        li.appendChild(a); li.appendChild(by); li.appendChild(x); ul.appendChild(li);
      });
      p.className = "muted small"; p.textContent = "Textbooks and manuals you saved from Skills & Trades. They open from this device, even offline.";
      sec.appendChild(h); sec.appendChild(ul); sec.appendChild(p);
      card.parentNode.insertBefore(sec, card.nextSibling);
      if (location.hash === "#guides") sec.scrollIntoView();
    }).catch(function () {});
  }

  function shelf() {
    if (!$("shelf") || !window.fetch) return;
    fetch("/offline/books.json", { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (d) {
      books = d.books || [];
      return savedBooks();
    }).then(function (saved) {
      books = books.concat(saved);
      // Rebuild the shelf from what this device really has.
      var ul = $("shelf"); ul.textContent = "";
      books.forEach(function (b) {
        var li = document.createElement("li"), a = document.createElement("a"), t = document.createElement("b"), au = document.createElement("span"), bl = document.createElement("span");
        a.href = "#read-" + b.key; a.setAttribute("data-key", b.key); t.textContent = b.title; a.appendChild(t);
        au.className = "muted"; au.textContent = b.author; bl.className = "blurb"; bl.textContent = b.blurb;
        li.title = b.blurb; li.appendChild(a); li.appendChild(au); li.appendChild(bl);
        if (b.saved) {
          // Saved from Today on Wysp: kept in this browser only, and removable.
          li.className = "saved"; var tag = document.createElement("span"); tag.className = "saved-tag"; tag.textContent = "Saved"; li.appendChild(tag);
          var x = document.createElement("button"); x.type = "button"; x.className = "saved-x"; x.textContent = "\u00d7";
          x.setAttribute("aria-label", "Remove " + b.title + " from this device"); x.title = "Remove from this device";
          x.addEventListener("click", function (ev) { ev.preventDefault(); ev.stopPropagation(); unsave(b.gid).then(function () { li.remove(); books = books.filter(function (y) { return y !== b; }); }); });
          li.appendChild(x);
        }
        ul.appendChild(li);
      });
      document.querySelectorAll(".pick a[data-key]").forEach(function (a) { a.href = "#read-" + a.getAttribute("data-key"); });
      shelfNote();
      var q = new URLSearchParams(location.search).get("read");
      if (q && !location.hash) location.hash = "read-" + q; else route();
    }).catch(function () {});
    window.addEventListener("hashchange", route);
    $("rd-close").addEventListener("click", function () { history.pushState(null, "", location.pathname + location.search.replace(/[?&]read=[^&]*/, "")); close(); window.scrollTo(0, 0); });
    $("rd-toc").addEventListener("click", function () { location.hash = "read-" + book.key; });
    $("rd-go").addEventListener("click", function () { location.hash = "read-" + book.key + "-" + (parseInt($("rd-go").getAttribute("data-ch"), 10) + 1); });
    $("rd-list").addEventListener("click", function (ev) {
      var li = ev.target.closest && ev.target.closest("li[data-n]");
      if (li && ev.target.tagName !== "A") location.hash = "read-" + book.key + "-" + li.getAttribute("data-n");
    });
    $("rd-find").addEventListener("input", function () {
      var q = this.value.trim().toLowerCase();
      $("rd-list").querySelectorAll("li").forEach(function (li) { li.hidden = q && li.textContent.toLowerCase().indexOf(q) < 0; });
    });
    var rsz = null, lastW = window.innerWidth, lastH = window.innerHeight;
    window.addEventListener("resize", function () {
      // A new window size means new page breaks; stay on the paragraph you were reading.
      // (Phones fire small height changes as the address bar slides; those are ignored.)
      if (Math.abs(window.innerWidth - lastW) < 2 && Math.abs(window.innerHeight - lastH) < 80) return;
      clearTimeout(rsz);
      rsz = setTimeout(function () {
        lastW = window.innerWidth; lastH = window.innerHeight;
        if (!book || $("rd-page").hidden || !pages[at]) return;
        var here = pages[at][0];
        pages = paginate(bodyStart(secs[ci]), secs[ci].e); at = 0;
        pages.forEach(function (p, i) { if (p[0] <= here) at = i; });
        draw();
      }, 250);
    });
    $("rd-prev").addEventListener("click", function () { turn(-1); });
    $("rd-next").addEventListener("click", function () { turn(1); });
    document.addEventListener("keydown", function (ev) {
      if (!book || /INPUT|TEXTAREA|SELECT/.test((ev.target || {}).tagName || "")) return;
      if (ev.key === "ArrowRight") turn(1);
      if (ev.key === "ArrowLeft") turn(-1);
    });
  }


  // ---------------------------------------------------------------- game
  var pause = function () {};

  function game() {
    var cv = $("sc");
    if (!cv || !cv.getContext) return;
    var ctx = cv.getContext("2d"), bestEl = $("sc-best"), scoreEl = $("sc-score"), pauseBtn = $("sc-pause");
    var W = 640, H = 300, col = {}, best = load("wysp-spark-best", 0) || 0;
    var mode = "ready", t = 0, score = 0, speed = 0, last = 0, raf = 0;
    var wisp, sparks, clouds, pops, trail, stars, nextSpark, nextCloud, spin = 0;
    var KINDS = [{ c: "#3FA9FF", p: 1, w: 60 }, { c: "#A45CFF", p: 2, w: 30 }, { c: "#FF4FA8", p: 5, w: 10 }];
    bestEl.textContent = best;

    function css(name, dflt) { var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim(); return v || dflt; }
    function colors() {
      col = { bg: css("--card", "#fff"), fg: css("--fg", "#1F2A44"), muted: css("--muted", "#5A6275"), line: css("--line", "#E4E1D8"),
              a: css("--accent", "#2B5CA8"), b: css("--accent-2", "#3D6B4F") };
      var dark = /^#?[0-3]/.test(col.bg.replace("#", "")) || /rgb\(\s*[0-6]?\d,/.test(col.bg);
      col.cloud = dark ? "rgba(150,160,185,.55)" : "rgba(120,130,150,.30)";
      col.cloudEdge = dark ? "rgba(190,200,220,.35)" : "rgba(90,100,120,.25)";
    }
    function size() {
      var w = Math.min(640, (cv.parentNode.clientWidth || 640)), dpr = window.devicePixelRatio || 1;
      W = Math.round(w); H = Math.max(220, Math.round(W * 0.47));
      cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + "px"; cv.style.height = H + "px";
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    function reset() {
      t = 0; score = 0; speed = 150; spin = 0;
      wisp = { x: W * 0.2, y: H / 2, dir: 1 };
      sparks = []; clouds = []; pops = []; trail = [];
      nextSpark = 0.3; nextCloud = 1.6;
      stars = []; for (var i = 0; i < 36; i++) stars.push({ x: Math.random() * W, y: Math.random() * H, r: Math.random() * 1.2 + 0.3 });
    }
    function pickKind() { var r = Math.random() * 100; return r < 60 ? KINDS[0] : r < 90 ? KINDS[1] : KINDS[2]; }
    function addCloud() {
      var r = 14 + Math.random() * 14, y = 20 + Math.random() * (H - 40), bumps = [];
      var n = 3 + Math.floor(Math.random() * 3);
      for (var i = 0; i < n; i++) bumps.push({ dx: (i - (n - 1) / 2) * r * 0.9, dy: (i % 2 ? -0.35 : 0.1) * r, r: r * (0.75 + Math.random() * 0.4) });
      clouds.push({ x: W + r * 3, y: y, bumps: bumps, drift: Math.random() * 6, sway: 8 + Math.random() * 10 });
    }

    function start() { colors(); size(); reset(); mode = "play"; pauseBtn.hidden = false; pauseBtn.textContent = "Pause"; last = 0; scoreEl.firstChild.nodeValue = "Best score: "; loop(0); }
    function over() {
      mode = "over"; cancelAnimationFrame(raf); pauseBtn.hidden = true;
      if (score > best) { best = score; save("wysp-spark-best", best); }
      bestEl.textContent = best;
      scoreEl.firstChild.nodeValue = "Score " + score + ". Best score: ";
      drawFrame(); banner("Score " + score + (score >= best && score > 0 ? " · new best!" : " · best " + best), "Tap or press Space to play again");
    }
    pause = function () {
      if (mode !== "play") return;
      mode = "pause"; cancelAnimationFrame(raf); pauseBtn.textContent = "Resume"; drawFrame(); banner("Paused", "Tap or press Space to keep going");
    };
    function resume() { mode = "play"; pauseBtn.textContent = "Pause"; last = 0; loop(0); }
    function act() {
      if (mode === "ready" || mode === "over") start();
      else if (mode === "pause") resume();
      else wisp.dir = -wisp.dir;
    }

    function step(dt) {
      t += dt; speed = Math.min(430, 150 + t * 7);
      var vy = Math.min(270, 120 + t * 3.5);
      wisp.y += wisp.dir * vy * dt;
      if (wisp.y < 12) { wisp.y = 12; wisp.dir = 1; }
      if (wisp.y > H - 12) { wisp.y = H - 12; wisp.dir = -1; }
      trail.push({ x: wisp.x, y: wisp.y }); if (trail.length > 16) trail.shift();
      trail.forEach(function (p) { p.x -= speed * dt * 0.6; });
      spin += dt * 4;
      stars.forEach(function (s) { s.x -= speed * dt * 0.12 * s.r; if (s.x < 0) { s.x += W; s.y = Math.random() * H; } });

      nextSpark -= dt; nextCloud -= dt;
      if (nextSpark <= 0) { sparks.push({ x: W + 10, y: 16 + Math.random() * (H - 32), k: pickKind(), ph: Math.random() * 6 }); nextSpark = 0.45 + Math.random() * 0.35; }
      if (nextCloud <= 0) { addCloud(); nextCloud = Math.max(0.55, 1.6 - t * 0.025) * (0.7 + Math.random() * 0.6); }

      sparks = sparks.filter(function (s) {
        s.x -= speed * dt; s.ph += dt * 5;
        var dx = s.x - wisp.x, dy = s.y - wisp.y;
        if (dx * dx + dy * dy < 18 * 18) {
          score += s.k.p;
          for (var i = 0; i < 8; i++) pops.push({ x: s.x, y: s.y, vx: Math.cos(i * 0.785) * 70, vy: Math.sin(i * 0.785) * 70, life: 0.4, c: s.k.c });
          return false;
        }
        return s.x > -10;
      });
      var hit = false;
      clouds = clouds.filter(function (c) {
        c.x -= speed * 0.85 * dt; c.drift += dt;
        var cy = c.y + Math.sin(c.drift) * c.sway * 0.3;
        c.bumps.forEach(function (b) { var dx = c.x + b.dx - wisp.x, dy = cy + b.dy - wisp.y, r = b.r * 0.85 + 7; if (dx * dx + dy * dy < r * r) hit = true; });
        c.cy = cy;
        return c.x > -80;
      });
      pops = pops.filter(function (p) { p.x += p.vx * dt; p.y += p.vy * dt; p.life -= dt; return p.life > 0; });
      return hit;
    }

    function drawWisp(x, y) {
      var g = ctx.createLinearGradient(x - 9, y - 9, x + 9, y + 9);
      g.addColorStop(0, col.a); g.addColorStop(1, col.b);
      for (var i = 0; i < trail.length; i++) {
        var p = trail[i]; ctx.globalAlpha = (i / trail.length) * 0.35; ctx.fillStyle = col.a;
        ctx.beginPath(); ctx.arc(p.x, p.y, 2 + i * 0.35, 0, 6.283); ctx.fill();
      }
      ctx.globalAlpha = 0.35; ctx.strokeStyle = col.a; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(x, y, 14, 0, 6.283); ctx.stroke();
      ctx.globalAlpha = 1; ctx.fillStyle = g;
      ctx.beginPath(); ctx.arc(x, y, 8, 0, 6.283); ctx.fill();
      [col.a, col.b, col.a].forEach(function (c, i) {
        var a = spin + i * 2.094; ctx.fillStyle = c;
        ctx.beginPath(); ctx.arc(x + Math.cos(a) * 14, y + Math.sin(a) * 14, 3.4, 0, 6.283); ctx.fill();
      });
    }
    function drawFrame() {
      ctx.fillStyle = col.bg; ctx.fillRect(0, 0, W, H);
      ctx.fillStyle = col.muted;
      stars.forEach(function (s) { ctx.globalAlpha = 0.35; ctx.beginPath(); ctx.arc(s.x, s.y, s.r, 0, 6.283); ctx.fill(); });
      ctx.globalAlpha = 1;
      sparks.forEach(function (s) {
        var r = 4 + Math.sin(s.ph) * 1.2;
        ctx.shadowColor = s.k.c; ctx.shadowBlur = 12; ctx.fillStyle = s.k.c;
        ctx.beginPath();
        for (var i = 0; i < 8; i++) { var a = i * 0.785 + s.ph * 0.3, rr = i % 2 ? r * 0.45 : r * 1.6; ctx.lineTo(s.x + Math.cos(a) * rr, s.y + Math.sin(a) * rr); }
        ctx.closePath(); ctx.fill(); ctx.shadowBlur = 0;
      });
      clouds.forEach(function (c) {
        ctx.fillStyle = col.cloud; ctx.strokeStyle = col.cloudEdge; ctx.lineWidth = 1;
        c.bumps.forEach(function (b) { ctx.beginPath(); ctx.arc(c.x + b.dx, (c.cy || c.y) + b.dy, b.r, 0, 6.283); ctx.fill(); });
      });
      pops.forEach(function (p) { ctx.globalAlpha = Math.max(0, p.life / 0.4); ctx.fillStyle = p.c; ctx.beginPath(); ctx.arc(p.x, p.y, 2, 0, 6.283); ctx.fill(); });
      ctx.globalAlpha = 1;
      drawWisp(wisp.x, wisp.y);
      if (mode === "play" || mode === "pause") {
        ctx.fillStyle = col.fg; ctx.font = "bold 18px system-ui, sans-serif"; ctx.textAlign = "right";
        ctx.fillText(String(score), W - 14, 28); ctx.textAlign = "left";
      }
    }
    function banner(big, small) {
      ctx.fillStyle = col.bg; ctx.globalAlpha = 0.82; ctx.fillRect(0, H / 2 - 42, W, 84); ctx.globalAlpha = 1;
      ctx.textAlign = "center"; ctx.fillStyle = col.fg; ctx.font = "bold 22px Georgia, serif"; ctx.fillText(big, W / 2, H / 2 - 6);
      ctx.fillStyle = col.muted; ctx.font = "15px system-ui, sans-serif"; ctx.fillText(small, W / 2, H / 2 + 22); ctx.textAlign = "left";
    }
    function loop(ts) {
      if (mode !== "play") return;
      var dt = last ? Math.min(0.05, (ts - last) / 1000) : 0; last = ts;
      if (step(dt)) { drawFrame(); over(); return; }
      drawFrame();
      raf = requestAnimationFrame(loop);
    }

    function typing(el) { return el && /INPUT|TEXTAREA|SELECT|BUTTON|A/.test(el.tagName || ""); }
    cv.addEventListener("pointerdown", function (ev) { ev.preventDefault(); cv.focus(); act(); });
    document.addEventListener("keydown", function (ev) {
      if (book || $("reader") && !$("reader").hidden) return;
      var mine = document.activeElement === cv || mode === "play";
      if (!mine || (typing(ev.target) && ev.target !== cv)) return;
      if (ev.key === " " || ev.key === "Enter") { ev.preventDefault(); act(); }
      else if (ev.key === "ArrowUp" && mode === "play") { ev.preventDefault(); wisp.dir = -1; }
      else if (ev.key === "ArrowDown" && mode === "play") { ev.preventDefault(); wisp.dir = 1; }
      else if ((ev.key === "p" || ev.key === "Escape") && mode === "play") pause();
    });
    pauseBtn.addEventListener("click", function () { if (mode === "play") pause(); else if (mode === "pause") resume(); });
    document.addEventListener("visibilitychange", function () { if (document.hidden) pause(); });
    window.addEventListener("resize", function () { if (mode !== "play") { size(); if (mode === "ready") { reset(); ready(); } else drawFrame(); } });

    function ready() { drawFrame(); banner("Spark Catcher", "Tap or press Space to start"); }
    colors(); size(); reset(); ready();
  }

  function go() { status(); game(); shelf(); guides(); tools(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", go); else go();
})();
