// Restore the theme before the first paint.
try {
  if (localStorage.getItem("relay.theme") === "dark") {
    document.documentElement.dataset.theme = "dark";
  }
  document.documentElement.classList.toggle("compact",localStorage.getItem("relay.sidebar")==="compact");
} catch {
  // Storage may be unavailable in a private browser.
}
