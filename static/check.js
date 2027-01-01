// On the "One quick step" page: a browser that runs scripts and keeps the js=1 cookie (the same for everyone)
// goes straight on to its results. Without the cookie the button stays, so this can never reload in a loop.
(function () {
  try {
    document.cookie = "js=1; Path=/; Max-Age=31536000; SameSite=Lax" + (location.protocol === "https:" ? "; Secure" : "");
    if (/(?:^|;\s*)js=1/.test(document.cookie)) location.reload();
  } catch (e) {}
})();
