"""The dashboard's themes: the list, the script that applies the saved one before the page paints, and the
picker in each page's header. Each theme's colours live in themes.css; the app roles on top are in base.css."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
THEMES_CSS = HERE / "themes.css"
BASE_CSS = HERE / "base.css"
DEFAULT = "paper"

# id, name, Google Fonts families, then ground, accent and highlight (theme-color and the picker's swatch)
THEMES = [
    ("paper", "Paper", "family=Instrument+Serif&family=Instrument+Sans:wght@400;500;600;700",
     "#f7f6f2", "#2f4fd6", "#c9d3f7"),
    ("graphite", "Graphite", "family=Manrope:wght@400;500;600;700;800",
     "#0f1115", "#f6b24a", "#4fd1c5"),
    ("trailhead", "Trailhead",
     "family=Fraunces:ital,opsz,wght@0,9..144,500..800;1,9..144,500..700&family=DM+Sans:opsz,wght@9..40,400..700",
     "#13201a", "#ef7a4a", "#f4b942"),
    ("race-day", "Race Day", "family=Anton&family=Inter:wght@400;500;600;700;800",
     "#e9e6df", "#d7261e", "#ffd400"),
    ("riso-zine", "Riso Zine", "family=Bowlby+One&family=Space+Mono:wght@400;700",
     "#f4efe4", "#3255a4", "#ff48b0"),
    ("arcade", "Arcade", "family=Space+Grotesk:wght@400..700&family=Silkscreen",
     "#0d0b1f", "#c8ff3d", "#ff4fa3"),
    ("sunrise", "Sunrise", "family=Bricolage+Grotesque:opsz,wght@12..96,400..800",
     "#fff4e4", "#ff5a3c", "#4aa8ff"),
    ("headlamp", "Headlamp", "family=Geist:wght@400;500&family=Geist+Mono:wght@400;500",
     "#0b0d14", "#8fc1ff", "#eef0f5"),
]

# Runs in <head> before anything paints: sets data-theme, loads only that theme's fonts and sets the
# theme-color. setTheme() switches live; map pages reload, since their canvases read colours once.
_SCRIPT = """<script>
(function () {
  var T = %s, D = %s, root = document.documentElement, t;
  try { t = localStorage.getItem("theme"); } catch (e) {}
  var asked = new URLSearchParams(location.search).get("theme");  // ?theme=arcade picks (and keeps) a theme
  if (T[asked]) { t = asked; try { localStorage.setItem("theme", t); } catch (e) {} }
  if (!T[t]) t = D;
  var font = document.createElement("link"), meta = document.createElement("meta");
  font.rel = "stylesheet"; meta.name = "theme-color";
  // page buttons some themes name their own way (Arcade's game words)
  var LABELS = { arcade: { "/explorer": "Map tiles", "/shoes": "Gear", "/wellness": "Energy" } };
  function label(id) {
    document.querySelectorAll(".markers a.marker").forEach(function (a) {
      var text = a.lastChild;
      if (!a.dataset.text) a.dataset.text = text.textContent;
      text.textContent = (LABELS[id] || {})[a.getAttribute("href")] || a.dataset.text;
    });
  }
  function apply(id) {
    root.dataset.theme = id;
    label(id);
    font.href = "https://fonts.googleapis.com/css2?" + T[id][0] + "&display=swap";
    meta.content = T[id][1];
  }
  apply(t);
  document.head.append(font, meta);
  window.setTheme = function (id) {
    if (!T[id]) return;
    try { localStorage.setItem("theme", id); } catch (e) {}
    if (document.querySelector(".leaflet-container")) { location.reload(); return; }
    apply(id);
    document.querySelectorAll("[data-theme-id]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.themeId === id)); });
    window.dispatchEvent(new Event("themechange"));
  };
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-theme-id]");
    if (b) { setTheme(b.dataset.themeId); b.closest("details").open = false; }
  });
  document.addEventListener("DOMContentLoaded", function () {
    label(root.dataset.theme);
    document.querySelectorAll("[data-theme-id]").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.themeId === root.dataset.theme)); });
  });
})();
</script>
"""
PRECONNECT = """<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
"""


def head_script():
    table = {tid: [fonts, ground] for tid, _, fonts, ground, *_ in THEMES}
    return PRECONNECT + _SCRIPT % (json.dumps(table), json.dumps(DEFAULT))


def picker():
    """The palette button and its list of themes, each with a swatch of its ground and two accents."""
    options = "".join(
        f'<button type="button" data-theme-id="{tid}" aria-pressed="false">'
        f'<span class="swatch" style="background: {ground}"><i style="background: {a}"></i>'
        f'<i style="background: {b}"></i></span>{name}</button>'
        for tid, name, _, ground, a, b in THEMES)
    return ('<details class="theme-pick"><summary class="marker" aria-label="Theme">'
            '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2a8 8 0 1 0 0 16c1.1 0 1.6-.8 1.6-1.6 '
            '0-1-.8-1.4-.8-2.2 0-.9.7-1.4 1.6-1.4H14a4 4 0 0 0 4-4C18 5 14.4 2 10 2Z"/>'
            '<circle cx="6" cy="9" r="1.3"/><circle cx="9" cy="5.6" r="1.3"/><circle cx="13.4" cy="6.6" r="1.3"/>'
            f'</svg>Theme</summary><div class="theme-menu" role="group" aria-label="Theme">{options}</div></details>')


def inline_styles():
    """Both stylesheets, for a page shown without the dashboard to serve them."""
    return f"<style>{THEMES_CSS.read_text(encoding='utf-8')}\n{BASE_CSS.read_text(encoding='utf-8')}</style>"
