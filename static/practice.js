/* Wysp study help: practice counts kept on this device only (localStorage "wysp-practice").
   Nothing is sent anywhere. Each problem counts once, the first time it's checked. */
(function () {
  var KEY = "wysp-practice";
  function load() { try { return JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch (e) { return {}; } }
  function save(d) { try { localStorage.setItem(KEY, JSON.stringify(d)); } catch (e) {} }
  var data = load();
  var res = document.querySelector(".st-res[data-kind]");
  var form = document.querySelector(".st-answer");
  if (res && form) {
    var kind = res.getAttribute("data-kind"), ok = res.getAttribute("data-ok") === "1";
    var seed = (form.querySelector("input[name=s]") || {}).value || "";
    var k = data[kind] || { tried: 0, right: 0, seen: [] };
    if (k.seen.indexOf(seed) < 0) {
      k.seen.push(seed); if (k.seen.length > 40) k.seen.shift();
      k.tried += 1; if (ok) k.right += 1;
      data[kind] = k; save(data);
    }
  }
  var count = document.querySelector(".st-count");
  if (count && form) {
    var kd = (form.querySelector("input[name=k]") || {}).value;
    var c = data[kd];
    if (c && c.tried) {
      count.textContent = "On this device: " + c.right + " right out of " + c.tried + " tried. ";
      var b = document.createElement("button"); b.type = "button"; b.className = "btn-lite st-clear"; b.textContent = "Clear";
      b.addEventListener("click", function () { delete data[kd]; save(data); count.hidden = true; });
      count.appendChild(b); count.hidden = false;
    }
  }
  if (form && !res) { var first = form.querySelector("input:not([type=hidden])"); if (first && window.innerWidth > 700) first.focus(); }
  /* on /students, show counts beside each practice button */
  var links = document.querySelectorAll(".st-prac a.st-btn");
  for (var i = 0; i < links.length; i++) {
    var m = /[?&]k=([a-z_0-9]+)/.exec(links[i].getAttribute("href") || "");
    if (m && data[m[1]] && data[m[1]].tried) {
      var s = document.createElement("span"); s.className = "st-done";
      s.textContent = data[m[1]].right + "/" + data[m[1]].tried;
      s.title = "Right out of tried, on this device";
      links[i].appendChild(s);
    }
  }
})();
