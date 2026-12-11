// Tells Wysp your time zone (a name like "America/New_York", nothing else), so
// "On this day" and "Word of the day" follow your own date, not the server's.
(function () {
  try {
    var tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (!tz || !/^[A-Za-z_]+(\/[A-Za-z0-9_+-]+){0,2}$/.test(tz)) return;
    var had = (document.cookie.match(/(?:^|;\s*)tz=([^;]*)/) || [])[1];
    if (had !== tz) {
      document.cookie = "tz=" + tz + "; Path=/; Max-Age=31536000; SameSite=Lax" + (location.protocol === "https:" ? "; Secure" : "");
    }
    // If the page was made for a different day than yours, reload once with the right day.
    var d = new Date(), pad = function (n) { return (n < 10 ? "0" : "") + n; };
    var mine = d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
    var shown = document.body.getAttribute("data-day");
    if (shown && shown !== mine && had !== tz && !sessionStorage.getItem("wysp-tz")) {
      sessionStorage.setItem("wysp-tz", "1");
      location.reload();
    }
  } catch (e) {}
})();
