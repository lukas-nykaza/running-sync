#!/usr/bin/env python3
"""Running dashboard for the .fit runs in COROS/, HealthFit/ and garmin/, served locally.

Usage:
    python3 dashboard.py               # start the dashboard and open it in your browser
    python3 dashboard.py --port 9000   # use another port (default 8765)
    python3 dashboard.py --no-browser  # just start the server
    python3 dashboard.py --tailscale   # also let your Tailscale devices (your iPhone) open it

Only this Mac and, with --tailscale, devices signed in to your Tailscale account can open it;
anyone else on the same Wi-Fi is refused. install_dashboard.sh runs it this way in the background.

Shows weekly, monthly and yearly mileage plus a list of runs; click a run to open
its map (built by fit_map.py); /explorer maps every tile you've run through, and tapping
a tile lists the runs that passed through it; /heatmap draws every route on one map.
Reload the page to pick up newly synced runs.
Stop the server with Ctrl+C.

Each file's distance is cached in runs_cache.json, so only new files are read.
Weeks run Monday to Sunday. Standard library only.
"""

import argparse
import gzip
import html
import http.server
import ipaddress
import json
import math
import os
import pwd
import re
import shutil
import socket
import statistics
import struct
import subprocess
import threading
import time
import urllib.parse
import webbrowser
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from explorer import ZOOMS, explorer_data, files_in_tile, new_tiles
from fit_map import build_activity, read_fit, render_page
import manual_runs
import shoes
import themes
from heatmap import heat_data, routes, thumbnail

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("RUNNING_DATA_DIR") or HERE).resolve()  # your runs and settings (in the cloud, a mounted bucket)
RUN_DIRS = [DATA / "COROS", DATA / "HealthFit", DATA / "garmin"]
CACHE_FILE = DATA / "runs_cache.json"
DELETED_DIR = DATA / "deleted"  # deleted runs' .fit files, kept in case one should come back
TEMPLATE = HERE / "dashboard_template.html"
EXPLORER_TEMPLATE = HERE / "explorer_template.html"
HEATMAP_TEMPLATE = HERE / "heatmap_template.html"
SHOES_TEMPLATE = HERE / "shoes_template.html"
WELLNESS_TEMPLATE = HERE / "wellness_template.html"
MANUAL_TEMPLATE = HERE / "manual_run_template.html"
WELLNESS_FILE = DATA / "wellness.json"  # written by sync_fit.py
ICON_FILE = DATA / "icon.png"  # optional: your own Home Screen icon (square PNG, 180×180 or larger)
METERS_PER_MILE = 1609.344
TAILNET = ipaddress.ip_network("100.64.0.0/10")  # the addresses Tailscale gives devices
NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-(\d{2})(\d{2})(\d{2})-(.+?)-[^-]+\.fit$")


FIT_EPOCH = 631065600  # FIT timestamps count seconds from 1989-12-31 UTC
SUMMARY_VERSION = 2  # bump when run_summary changes, so cached summaries are re-read


def run_summary(path):
    """Distance (meters), moving time (seconds), sport and local start time of one .fit file."""
    meters = seconds = 0.0
    sport = start = sub_sport = offset = first_record = None
    for num, fields in read_fit(path):
        if num == 18:  # session
            meters += (fields.get(9) or 0) / 100
            seconds += (fields.get(8) or fields.get(7) or 0) / 1000  # timer time; elapsed if missing
            sport = fields.get(5) if sport is None else sport
            sub_sport = fields.get(6) if sub_sport is None else sub_sport
            start = fields.get(2) if start is None else start
        elif num == 34 and fields.get(5) is not None and fields.get(253) is not None:  # activity: local offset
            offset = fields[5] - fields[253]
        elif num == 20 and first_record is None:
            first_record = fields.get(253)
    start = start or first_record
    local = None
    if start is not None:
        local = datetime.fromtimestamp(FIT_EPOCH + start + (offset or 0), timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return {"meters": meters, "seconds": seconds, "sport": sport, "subSport": sub_sport, "start": local}


LIST_EVERY = 30  # seconds: how often to look for new .fit files. A new run shows up at most this late.
_recorded_lock = threading.Lock()
_recorded = {"listed": None, "names": None, "entries": {}, "runs": {}, "copies": {}}


def _recorded_runs():
    """{sort key: run} for every .fit run, kept in memory between requests.

    In the cloud the run folders are a mounted bucket, where each file check is a network round trip, so
    checking all ~3,400 files on every request took seconds. Now the folders are listed (names only) at most
    every LIST_EVERY seconds, and only files new to this process are checked against runs_cache.json. Synced
    .fit files never change once they arrive. The cache file is rewritten only when something changed."""
    with _recorded_lock:
        now = time.monotonic()
        if _recorded["listed"] is not None and now - _recorded["listed"] < LIST_EVERY:
            return _recorded["runs"]
        files = [(folder, path) for folder in RUN_DIRS for path in sorted(folder.glob("*.fit"))]
        names = tuple(f"{folder.name}/{path.name}" for folder, path in files)
        _recorded["listed"] = now
        if names == _recorded["names"]:
            return _recorded["runs"]
        known, disk, fresh, changed, runs, copies = _recorded["entries"], None, {}, False, {}, {}
        for (folder, path), key in zip(files, names):
            m = NAME_RE.match(path.name)
            entry = known.get(key)
            if entry is None:  # new to this process: check it against the saved summaries
                if disk is None:
                    disk = json.loads(CACHE_FILE.read_text()) if CACHE_FILE.exists() else {}
                stamp = f"{path.stat().st_size}:{int(path.stat().st_mtime)}:{SUMMARY_VERSION}"
                entry = disk.get(key)
                if not entry or entry["stamp"] != stamp or (not m and "start" not in entry):
                    try:
                        entry = {"stamp": stamp, **run_summary(path)}
                    except Exception as e:
                        print(f"  skip {key}: {e}")
                        continue
                    changed = True
            fresh[key] = entry
            if entry.get("sport") not in (None, 1):  # 1 = running
                continue
            if m:
                day, hh, mm, ss, kind = m.groups()
            elif entry.get("start"):
                day, clock = entry["start"].split()
                hh, mm, ss = clock.split(":")
                kind = "Indoor Running" if entry.get("subSport") == 1 else "Outdoor Running"
            else:
                continue
            copies.setdefault(day + hh + mm + ss, []).append(key)  # the same run in two folders
            runs.setdefault(day + hh + mm + ss, {
                "file": key, "date": day, "time": f"{hh}:{mm}", "name": kind,
                "miles": round(entry["meters"] / METERS_PER_MILE, 3), "seconds": round(entry["seconds"]),
            })
        before = disk if disk is not None else known
        if changed or fresh.keys() != before.keys():
            CACHE_FILE.write_text(json.dumps(fresh))
        _recorded.update(names=names, entries=fresh, runs=runs, copies=copies)
        return runs


def delete_recorded(rel):
    """Delete a recorded run: move its .fit file, and any copy of the same run in another folder (which would
    otherwise take its place), to deleted/<folder>/, out of every total, chart and map. Nothing is erased: a
    file moved back to its folder returns as it was, shoe included. The hourly sync won't fetch it again: it
    remembers what it downloaded. Returns an error message, or None."""
    _recorded_runs()
    with _recorded_lock:
        files = next((f for f in _recorded["copies"].values() if rel in f), None)
        if not files:
            return "That run isn't in your list"
        for f in files:
            path = (DATA / f).resolve()
            if path.suffix.lower() != ".fit" or path.parent not in RUN_DIRS or not path.is_file():
                return "That run isn't in your list"
        for f in files:
            target = DELETED_DIR / f
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(DATA / f, target)
        _recorded["listed"] = None  # list the folders again on the next request, so it's gone at once
    print(f"Deleted {', '.join(files)} (moved to {DELETED_DIR.name}/)", flush=True)
    return None


def load_runs():
    """All runs, oldest first, as dicts for the page. The same run in two folders counts once.

    Files named like the sync's (2026-10-18-074144-Outdoor Running-COROS.fit) take their date and
    name from the file name; any other .fit file (e.g. a Garmin export, 12345_ACTIVITY.fit) is
    read for its start time. Files that aren't runs (rides, walks, ...) are skipped. The recorded runs
    come from memory (_recorded_runs); runs logged by hand are read fresh every time, since the phone
    can change them."""
    runs = dict(_recorded_runs())
    for r in manual_runs.runs():  # logged by hand; never merged with a recorded run at the same time
        runs[r["date"] + r["time"].replace(":", "") + "00~" + r["file"]] = r
    return [runs[k] for k in sorted(runs)]


def gps_runs():
    """The runs with a .fit file to read routes from (not the ones logged by hand)."""
    return [r for r in load_runs() if not r.get("manual")]


def tailscale_ip():
    """This Mac's Tailscale address, or None when Tailscale isn't connected."""
    try:
        out = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for ip in re.findall(r"inet (\d+\.\d+\.\d+\.\d+) -->", out):  # Tailscale's tunnel is point-to-point
        if ipaddress.ip_address(ip) in TAILNET:
            return ip
    return None


def tailscale_name(ip):
    """This Mac's Tailscale name (e.g. my-mac.tail1234.ts.net), looked up from its Tailscale address."""
    try:
        name = socket.gethostbyaddr(ip)[0]
    except (OSError, TypeError):
        return None
    return name if name.endswith(".ts.net") else None


def message_page(title, heading, body):
    """A plain page in the dashboard's style, for when there's nothing to show yet."""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>
  main {{ max-width: 640px; }}
  .card {{ margin-top: var(--space-4); }}
  p, li {{ color: var(--ink-muted); }} li {{ margin: 8px 0; }} code {{ font-size: 14px; }}
</style></head><body><main><header class="page-head"><!--TOPO--><h1>{html.escape(heading)}</h1><!--MARKERS--></header>{body}</main></body></html>"""


def welcome_page():
    """Shown until the first run arrives: what to do next, given how far setup has got."""
    key = env_value("INTERVALS_API_KEY")
    key_ok = bool(key) and key != "your_key_here"
    steps = [
        ("Add your Intervals.icu API key to <code>.env</code> (see README)." if not key_ok
         else "✓ Your Intervals.icu API key is set."),
        "Download your runs: <code>python3 sync_fit.py --since 2024-01-01</code> (any start date you like). "
        "After that, <code>bash install_schedule.sh</code> keeps them coming every hour.",
        "Or drop <code>.fit</code> files you already have into the <code>COROS/</code>, <code>HealthFit/</code> or "
        "<code>garmin/</code> folder. Any file name works; files that aren't runs are skipped.",
        "Reload this page.",
    ]
    items = "".join(f"<li>{s}</li>" for s in steps)
    return message_page("Running Dashboard", "No runs yet",
                        f"<p>Once some runs are here, this page shows your mileage, maps and more.</p>"
                        f'<div class="card"><ol>{items}</ol></div>')


def env_value(name):
    """A setting from the environment (how the cloud passes them), else from .env."""
    if os.environ.get(name):
        return os.environ[name]
    env = HERE / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name:
                return value.strip().strip('"').strip("'")
    return None


def runner_name():
    """The first name some themes greet you by: DASHBOARD_NAME in .env, else the first word of this Mac
    account's full name."""
    name = env_value("DASHBOARD_NAME")
    if not name and not Handler.cloud:  # a server's account name (root) is nobody's name
        try:
            name = pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].split()[0]
        except (KeyError, IndexError):
            name = None
    return name


def explorer_summary(runs):
    """Tile count and biggest square at zoom 14, for the dashboard; None without GPS runs."""
    tiles = explorer_data([DATA / r["file"] for r in runs if not r.get("manual")])[str(ZOOMS[0])]
    if not tiles["tiles"]:
        return None
    n, y = tiles["square"]["n"], tiles["square"]["y"]
    lat = math.atan(math.sinh(math.pi * (1 - 2 * (y + n / 2) / 2 ** ZOOMS[0])))
    tile_miles = 24901 * math.cos(lat) / 2 ** ZOOMS[0]  # Earth's circumference over tiles around it
    return {"tiles": len(tiles["tiles"]), "n": n, "miles": round(n * tile_miles, 1)}


def latest_night(days, key, ranged):
    """A wellness value's latest night, its 7-day average and how it sits against your normal range.

    The same rules as the Wellness page: the range is the average ± one standard deviation of the
    60 nights before, and needs 14 of them."""
    nights = [d for d in sorted(days) if days[d].get(key) is not None]
    if not nights:
        return None
    last = date.fromisoformat(nights[-1])
    value = days[nights[-1]][key]

    def between(first, stop):
        when = (str(last + timedelta(days=i)) for i in range(first, stop))
        return [days[d][key] for d in when if days.get(d, {}).get(key) is not None]

    week = between(-6, 1)
    night = {"date": nights[-1], "value": value, "avg": statistics.mean(week) if len(week) >= 3 else None, "state": None}
    before = between(-60, 0)
    if ranged and len(before) >= 14:
        mean, spread = statistics.mean(before), statistics.pstdev(before)
        night["state"] = "low" if value < mean - spread else "high" if value > mean + spread else "in"
    return night


def camp_report():
    """The latest HRV, resting heart rate and sleep, for the dashboard; None without wellness data."""
    days = json.loads(WELLNESS_FILE.read_text(encoding="utf-8")) if WELLNESS_FILE.exists() else {}
    if not days:
        return None
    return {"hrv": latest_night(days, "hrv", True), "restingHR": latest_night(days, "restingHR", True),
            "sleep": latest_night(days, "sleepSecs", False)}


def dashboard_page(port):
    ip = tailscale_ip() if Handler.tailscale else None
    host = tailscale_name(ip) or ip
    phone = f"http://{host}:{port}/" if host else None
    runs = load_runs()
    if not runs:
        return welcome_page()
    data = json.dumps({"runs": runs, "phone": phone, "shoes": shoes.summary(runs), "place": env_value("DASHBOARD_PLACE"),
                       "runner": runner_name(),
                       "explorer": explorer_summary(runs), "camp": camp_report()}).replace("</", "<\\/")
    return TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", data)


NO_GPS = ("<p>The explorer map and heatmap need runs with GPS. Treadmill runs and files without a route "
          "don't have any, so there's nothing to draw yet.</p>")


def explorer_page():
    runs = gps_runs()
    if not runs:
        return welcome_page()
    result = explorer_data([DATA / r["file"] for r in runs])
    if not result[str(ZOOMS[0])]["tiles"]:
        return message_page("Explorer Tiles", "No GPS runs yet", NO_GPS)
    data = json.dumps(result, separators=(",", ":"))
    return EXPLORER_TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", data)


def shoes_page():
    data = json.dumps(shoes.summary(load_runs())).replace("</", "<\\/")
    return SHOES_TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", data)


def wellness_page():
    days = json.loads(WELLNESS_FILE.read_text(encoding="utf-8")) if WELLNESS_FILE.exists() else {}
    if not days:
        return message_page("Wellness", "No wellness data yet", (
            "<p>Sleep, resting heart rate, HRV and sleeping heart rate show up here once your watch shares "
            "them with Intervals.icu (for COROS, in Intervals.icu Settings, under the COROS connection).</p>"
            "<p>The hourly sync downloads them. To get them now, run <code>python3 sync_fit.py</code>, "
            "then reload this page.</p>"))
    data = json.dumps({"days": [{"date": d, **v} for d, v in sorted(days.items())]})
    return WELLNESS_TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", data.replace("</", "<\\/"))


def shoe_picker(rel):
    """A "Shoe" menu for a run's page; changing it saves straight away."""
    state = shoes.summary(load_runs())
    current = state["runs"].get(rel, "")
    options = '<option value="">No shoe</option>' + "".join(
        f'<option value="{html.escape(s["id"])}"{" selected" if s["id"] == current else ""}>'
        f'{html.escape(s["name"])} ({s["miles"]:,.0f} mi)</option>' for s in state["shoes"])
    if not state["shoes"]:
        body = '<span class="shoe-note">No shoes yet. <a href="/shoes">Add a shoe</a></span>'
    else:
        body = (f'<label for="shoeSelect">Shoe</label> <select id="shoeSelect">{options}</select>'
                f' <span class="shoe-note" id="shoeSaved" role="status"></span>'
                f' <a class="shoe-note" href="/shoes">Manage shoes</a>')
    return f"""<div class="shoe-picker">{body}</div>
<style>
  .shoe-picker {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; margin: 14px 0 0;
                  font-size: 14px; color: var(--ink-muted); }}
  .shoe-picker select {{ max-width: 100%; }}
  .shoe-note {{ color: var(--ink-muted); font-size: 13px; }}
  .shoe-picker a {{ text-decoration: none; }}
</style>
<script>
  document.getElementById("shoeSelect")?.addEventListener("change", async e => {{
    const note = document.getElementById("shoeSaved");
    note.textContent = "Saving…";
    try {{
      const res = await fetch("/api/shoes", {{ method: "POST", headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ action: "assign", file: {json.dumps(rel)}, shoe: e.target.value || null }}) }});
      const out = await res.json();
      note.textContent = res.ok ? "Saved" : (out.error || "Couldn't save");
    }} catch (err) {{ note.textContent = "Couldn't save. Is the dashboard running?"; }}
  }});
</script>"""


def delete_control(rel):
    """The "Delete run" button at the foot of a recorded run's page. It asks first, then returns to the list."""
    return f"""<div class="run-delete">
  <button type="button" class="danger" id="deleteRun">Delete run</button>
  <span class="run-delete-note" id="deleteNote" role="status"></span>
</div>
<style>
  .run-delete {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; margin: 32px 0 0; padding-top: 16px;
                 border-top: 1px solid var(--line); }}
  .run-delete .danger {{ color: var(--warn-text); }}
  .run-delete-note {{ color: var(--warn-text); font-size: 13px; }}
</style>
<script>
  document.getElementById("deleteRun").addEventListener("click", async () => {{
    if (!confirm("Delete this run? It comes out of your totals, charts, maps and shoe miles.")) return;
    const note = document.getElementById("deleteNote");
    note.textContent = "Deleting…";
    try {{
      const res = await fetch("/api/runs", {{ method: "POST", headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ action: "delete", file: {json.dumps(rel)} }}) }});
      const out = await res.json();
      if (res.ok) location.replace("/#runs");
      else note.textContent = out.error || "Couldn't delete";
    }} catch (err) {{ note.textContent = "Couldn't delete. Is the dashboard running?"; }}
  }});
</script>"""


def heatmap_page():
    runs = gps_runs()
    if not runs:
        return welcome_page()
    routes = heat_data(runs)
    if not routes:
        return message_page("Running Heatmap", "No GPS runs yet", NO_GPS)
    data = json.dumps({"runs": routes}, separators=(",", ":"))
    return HEATMAP_TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", data)


def route_thumbs(query):
    """JSON {run file: SVG path} for the runs asked for, leaving out any without a route. size=large draws
    each one in a 360×240 box with far more points (the Headlamp home screen's last-run route)."""
    known = routes(gps_runs())
    box = dict(width=360, height=240, pad=12, points=600) if query.get("size") == ["large"] else {}
    files = query.get("f", [])[:10 if box else 100]
    return json.dumps({f: path for f in files if (path := thumbnail(known.get(f, []), **box))})


def tile_runs(query):
    """JSON list of the runs through one explorer tile, newest first; None for a bad request."""
    try:
        z, key = int(query.get("z", [""])[0]), int(query.get("k", [""])[0])
    except ValueError:
        return None
    if z not in ZOOMS or not 0 <= key < 4 ** z:
        return None
    files = files_in_tile(z, key)
    runs = [r for r in load_runs() if r["file"] in files]
    return json.dumps({"z": z, "key": key, "runs": runs[::-1]})


# A "← Dashboard" link added to fit_map.py's run page ("← Explorer" when opened from the explorer
# map). Going back in history returns to the same spot in the list it came from; opened directly
# (no history), it goes to the dashboard's front page.
BACK_LINK = """<a class="to-dashboard" href="/" onclick="if (history.length > 1 &&
  document.referrer.startsWith(location.origin)) { history.back(); return false; }">← Dashboard</a>
<script>  // came from the explorer map? say so, since going back returns there
  if (document.referrer.startsWith(location.origin + "/explorer"))
    document.querySelector(".to-dashboard").textContent = "← Explorer";
</script>"""
BACK_STYLE = """<style>
  .to-dashboard { display: inline-block; margin: 0 0 12px; color: var(--link); text-decoration: none;
                  font-size: 14px; font-weight: 500; }
  .to-dashboard:hover { text-decoration: underline; }
  @media (max-width: 760px) {  /* phones: the map comes first, so the link sits over its top (and scrolls away) */
    .to-dashboard { position: absolute; z-index: 1000; top: calc(10px + env(safe-area-inset-top)); left: 50%;
                    transform: translateX(-50%); margin: 0; padding: 7px 14px; border-radius: 999px;
                    background: var(--surface); border: 1px solid var(--line);
                    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.25); }
  }
</style>
"""


def manual_page(rel):
    """The page for a run logged by hand: its numbers, a shoe menu (not for cross training), and editing;
    None if unknown."""
    run = manual_runs.get(rel)
    if not run:
        return None
    page = MANUAL_TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", json.dumps(run).replace("</", "<\\/"))
    return page.replace("<!--SHOE-->", "" if run.get("cross") else shoe_picker(rel), 1)


def map_page(rel):
    """fit_map.py's page for one run, or None if rel isn't one of the run files."""
    path = (DATA / rel).resolve()
    if path.suffix.lower() != ".fit" or path.parent not in RUN_DIRS or not path.is_file():
        return None
    try:
        page = render_page(build_activity(path))
        # which of this run's explorer tiles no earlier run had reached (drawn mustard on its map)
        history = json.dumps({"newTiles": new_tiles(rel, gps_runs())}).replace("</", "<\\/")
        page = page.replace("</head>", f"<script>window.RUN_HISTORY = {history};</script>\n</head>", 1)
        page = page.replace("</head>", BACK_STYLE + "</head>", 1).replace("<aside>", "<aside>\n  " + BACK_LINK, 1)
        page = page.replace("</header>", "</header>\n" + shoe_picker(rel), 1)
        return page.replace("</aside>", delete_control(rel) + "\n</aside>", 1)
    except ValueError as e:  # e.g. a treadmill run with no GPS track
        return (f"<!doctype html><head><meta charset='utf-8'><title>No map</title>"
                f"<meta name='viewport' content='width=device-width, initial-scale=1'></head>"
                f"<body><main><p>{BACK_LINK}</p><p>{html.escape(str(e))}</p>{shoe_picker(rel)}{delete_control(rel)}</main>")


# The saved theme (applied before first paint, with its fonts and theme-color) and the shared styles, added
# first in every page's <head>, so a page's own styles come after
THEME_HEAD = themes.head_script() + """<link rel="stylesheet" href="/themes.css">
<link rel="stylesheet" href="/base.css">
"""
# Files served as they are: the theme stylesheets, and the home screen's per-theme layout
STATIC = {"/themes.css": (themes.THEMES_CSS, "text/css; charset=utf-8"),
          "/base.css": (themes.BASE_CSS, "text/css; charset=utf-8"),
          "/home.css": (HERE / "home.css", "text/css; charset=utf-8"),
          "/home.js": (HERE / "home.js", "text/javascript; charset=utf-8")}
# The contour lines behind a page's title; a page shows them with <!--TOPO--> in its header
TOPO = """<svg class="topo" viewBox="0 0 640 360" aria-hidden="true"><path d="M380 170C380 134,464 142,460 175S412 208,380 170Z"/><path d="M346 170C346 103,501 118,494 175S405 240,346 170Z"/><path d="M312 170C312 73,539 94,528 175S398 273,312 170Z"/><path d="M278 170C278 42,576 71,562 175S392 305,278 170Z"/><path d="M244 170C244 12,614 47,596 175S385 337,244 170Z"/><path d="M210 170C210 -19,651 23,630 175S378 370,210 170Z"/><path d="M176 170C176 -50,688 -1,664 175S371 402,176 170Z"/><path d="M142 170C142 -80,726 -25,698 175S364 434,142 170Z"/></svg>"""

# The trail markers; a page shows them with <!--MARKERS--> in its header
MARKERS = [("/explorer", "Explorer tiles", "--cat-1"), ("/heatmap", "Heatmap", "--cat-2"),
           ("/shoes", "Shoes", "--cat-3"), ("/wellness", "Wellness", "--cat-4")]


def markers(here):
    """Links to every other page, starting with the way back to the dashboard."""
    links = ['<a class="marker" href="/">← Dashboard</a>'] if here != "/" else []
    links += [f'<a class="marker" href="{path}"><i style="--c: var({color})"></i>{text}</a>'
              for path, text, color in MARKERS if path != here]
    return f'<nav class="markers" aria-label="Pages">{"".join(links)}{themes.picker()}</nav>'


# Home Screen web app: icon and name, added to every page
APP_HEAD = """<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="icon" type="image/png" href="/apple-touch-icon.png">
<meta name="apple-mobile-web-app-title" content="Running">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
"""


def png(width, height, pixel):
    """Encode an RGB image as PNG; pixel(x, y) returns an (r, g, b) tuple."""
    raw = b"".join(b"\0" + bytes(c for x in range(width) for c in pixel(x, y)) for y in range(height))
    chunk = lambda kind, data: (struct.pack(">I", len(data)) + kind + data
                                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def default_icon(size=180):
    """Explorer-style icon: a 4×4 grid of visited tiles (lake blue) around a 2×2 biggest square (terracotta)."""
    rgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
    background, empty, blue, orange = rgb("#13201a"), rgb("#233a2f"), rgb("#7fb6e0"), rgb("#ef7a4a")  # Trailhead colours
    pattern = ["BB.B", "BOOB", ".OOB", "BBB."]
    margin, gap = size * 22 // 180, size * 6 // 180
    cell = (size - 2 * margin - 3 * gap) / 4

    def pixel(x, y):
        cx, cy = (x - margin) / (cell + gap), (y - margin) / (cell + gap)
        col, row = int(cx), int(cy)
        if not (0 <= cx < 4 and 0 <= cy < 4) or (cx - col) * (cell + gap) >= cell or (cy - row) * (cell + gap) >= cell:
            # the gaps inside the orange square are filled, so it reads as one block
            inside = margin + cell + gap <= x < margin + 3 * cell + 2 * gap and margin + cell + gap <= y < margin + 3 * cell + 2 * gap
            return orange if inside else background
        return {"B": blue, "O": orange, ".": empty}[pattern[row][col]]
    return png(size, size, pixel)


def icon_bytes():
    return ICON_FILE.read_bytes() if ICON_FILE.exists() else default_icon()


class Handler(http.server.BaseHTTPRequestHandler):
    tailscale = False  # set by main() with --tailscale
    cloud = False  # set by main() with --cloud

    def authorized(self):
        """This Mac always; otherwise only your Tailscale devices, reaching this Mac's Tailscale address.
        In the cloud, only requests that came through Google's sign-in (Identity-Aware Proxy), from ALLOWED_EMAIL
        when that's set: if IAP were ever turned off by mistake, the dashboard refuses everyone instead of
        opening up."""
        if self.cloud:
            user = self.headers.get("X-Goog-Authenticated-User-Email", "")  # "accounts.google.com:you@gmail.com"
            if not (self.headers.get("X-Goog-IAP-JWT-Assertion") and user):
                return False
            allowed = (env_value("ALLOWED_EMAIL") or "").lower()
            return not allowed or user.split(":")[-1].lower() == allowed
        client = self.client_address[0]
        if client in ("127.0.0.1", "::1"):
            return True
        if not self.tailscale:
            return False
        local = self.connection.getsockname()[0]
        return ipaddress.ip_address(client) in TAILNET and local == tailscale_ip()

    def do_GET(self):
        if not self.authorized():
            self.send_error(403, "Only your signed-in Google account can open the dashboard" if self.cloud
                            else "Only this Mac and your Tailscale devices can open the dashboard")
            return
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/":
            page = dashboard_page(self.server.server_address[1])
        elif url.path == "/explorer":
            page = explorer_page()
        elif url.path == "/heatmap":
            page = heatmap_page()
        elif url.path == "/shoes":
            page = shoes_page()
        elif url.path == "/wellness":
            page = wellness_page()
        elif url.path == "/api/shoes":
            page = json.dumps(shoes.summary(load_runs()))
        elif url.path == "/run":
            rel = urllib.parse.parse_qs(url.query).get("f", [""])[0]
            page = manual_page(rel) if rel.startswith(manual_runs.PREFIX) else map_page(rel)
        elif url.path == "/tile":
            page = tile_runs(urllib.parse.parse_qs(url.query))
        elif url.path == "/api/route-thumbs":
            page = route_thumbs(urllib.parse.parse_qs(url.query))
        elif url.path in STATIC:
            page = STATIC[url.path][0].read_text(encoding="utf-8")
        elif url.path in ("/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
            page = icon_bytes()
        else:
            page = None
        if page is None:
            self.send_error(404)
            return
        if isinstance(page, bytes):
            body, kind = page, "image/png"
        elif url.path in ("/tile", "/api/shoes", "/api/route-thumbs"):
            body, kind = page.encode("utf-8"), "application/json"
        elif url.path in STATIC:
            body, kind = page.encode("utf-8"), STATIC[url.path][1]
        else:
            page = page.replace("<head>", "<head>\n" + THEME_HEAD, 1).replace("<!--TOPO-->", TOPO, 1)
            page = page.replace("<!--MARKERS-->", markers(url.path), 1)
            body, kind = page.replace("</head>", APP_HEAD + "</head>", 1).encode("utf-8"), "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        if kind != "image/png":  # pages and data shrink a lot compressed (the heatmap from ~1.8 MB to ~0.7 MB)
            self.send_header("Vary", "Accept-Encoding")
            if "gzip" in self.headers.get("Accept-Encoding", ""):
                body = gzip.compress(body, 6)
                self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        """Shoe changes, manual runs and deleting runs. Only from this dashboard's own pages: other websites open in the same
        browser can't send JSON here (the browser would need permission, which this never grants)."""
        def reply(status, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        origin = self.headers.get("Origin")
        path = urllib.parse.urlsplit(self.path).path
        if (not self.authorized() or path not in ("/api/shoes", "/api/manual-runs", "/api/runs")
                or self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json"
                or (origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"))):
            reply(403, {"error": "Not allowed"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 10_000:
            reply(400, {"error": "Bad request"})
            return
        try:
            request = json.loads(self.rfile.read(length))
        except ValueError:
            reply(400, {"error": "Bad request"})
            return
        if not isinstance(request, dict):
            reply(400, {"error": "Bad request"})
            return
        if path == "/api/runs":  # deleting a recorded run (manual runs and cross training use /api/manual-runs)
            if request.get("action") != "delete" or not isinstance(request.get("file"), str):
                reply(400, {"error": "Bad request"})
                return
            error = delete_recorded(request["file"])
            reply(400, {"error": error}) if error else reply(200, {"deleted": request["file"]})
            return
        if path == "/api/manual-runs":
            file, error = manual_runs.change(request)
            reply(400, {"error": error}) if error else reply(200, {"file": file})
            return
        runs = load_runs()
        error = shoes.change(request, runs)
        if error:
            reply(400, {"error": error})
        else:
            reply(200, shoes.summary(runs))

    def log_message(self, *args):
        pass


def main():
    p = argparse.ArgumentParser(description="Serve the running dashboard locally.")
    p.add_argument("--port", type=int, default=8765, help="port to serve on (default: 8765)")
    p.add_argument("--no-browser", action="store_true", help="don't open a browser automatically")
    p.add_argument("--tailscale", action="store_true",
                   help="also serve to your Tailscale devices (everyone else is refused)")
    p.add_argument("--cloud", action="store_true",
                   help="serve on Google Cloud Run behind Identity-Aware Proxy (see deploy_gcp.sh)")
    args = p.parse_args()

    if args.cloud:
        return serve_cloud()

    url = f"http://127.0.0.1:{args.port}/"
    if not args.tailscale:  # already serving (e.g. the background dashboard)? Just open that one.
        try:
            socket.create_connection(("127.0.0.1", args.port), timeout=1).close()
            print(f"The dashboard is already running at {url}")
            if not args.no_browser:
                webbrowser.open(url)
            return
        except OSError:
            pass
    Handler.tailscale = args.tailscale
    try:
        server = http.server.ThreadingHTTPServer(("0.0.0.0" if args.tailscale else "127.0.0.1", args.port), Handler)
    except OSError:
        # most likely the background dashboard (install_dashboard.sh) is already serving this port
        print(f"Port {args.port} is already in use; the dashboard is probably already running at {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return

    print(f"{len(load_runs())} runs loaded")  # fills the caches before the first page load
    explorer_page()
    heatmap_page()
    print(f"Dashboard at {url}  (Ctrl+C to stop)")
    if args.tailscale:
        ip = tailscale_ip()
        host = tailscale_name(ip) or ip
        print(f"On your phone (Tailscale): http://{host}:{args.port}/" if host
              else "Tailscale isn't connected yet; your phone can open the dashboard once it is.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()


def serve_cloud():
    """Cloud Run: listen on the port it gives, for requests that came through Google sign-in."""
    Handler.cloud = True
    port = int(os.environ.get("PORT", "8080"))
    server = http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Data in {DATA}; serving on port {port}", flush=True)
    # builds the in-memory runs, routes and tiles before the first page (startup CPU boost speeds this up)
    print(f"{len(load_runs())} runs loaded", flush=True)
    explorer_page()
    heatmap_page()
    server.serve_forever()


if __name__ == "__main__":
    main()
