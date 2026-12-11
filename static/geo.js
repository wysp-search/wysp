// "Use my location": asks the browser once, rounds to about 1 km, and reloads this
// search with it. Nothing is stored; the server keeps no logs.
document.querySelectorAll("[data-geo]").forEach(function (b) {
  if (!("geolocation" in navigator)) return;
  b.hidden = false;
  b.addEventListener("click", function () {
    b.disabled = true;
    b.textContent = "Finding you…";
    navigator.geolocation.getCurrentPosition(function (p) {
      var u = new URL(location.href);
      u.searchParams.set("ll", p.coords.latitude.toFixed(2) + "," + p.coords.longitude.toFixed(2));
      location.replace(u.toString());
    }, function () {
      b.disabled = false;
      b.textContent = "Location not available. Try again";
    }, { maximumAge: 600000, timeout: 10000, enableHighAccuracy: false });
  });
});
