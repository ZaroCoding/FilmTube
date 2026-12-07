// Shared by the three mockups: small helpers and screen switching (#home, #track, ...).
const D = window.DATA;
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const thumb = (v, size = "mqdefault") => `https://i.ytimg.com/vi/${v.id}/${size}.jpg`;
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const pad = (n, w = 2) => String(n).padStart(w, "0");
const each = (list, fn) => list.map(fn).join("");
const DONE = 3; // the mockup pretends the first three of the path are watched

function show() {
  const name = (location.hash || "#home").slice(1);
  const screens = [...document.querySelectorAll("[data-screen]")];
  const target = screens.some((s) => s.dataset.screen === name) ? name : "home";
  screens.forEach((s) => (s.hidden = s.dataset.screen !== target));
  document.querySelectorAll("nav a").forEach((a) =>
    a.toggleAttribute("aria-current", a.getAttribute("href") === "#" + target));
  scrollTo(0, 0);
}
addEventListener("hashchange", show);
addEventListener("submit", (e) => e.preventDefault());
