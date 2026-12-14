"""Runs logged by hand on the dashboard (no .fit file): a date, start time, distance and time.

Stored in manual_runs.json ("next" numbers new runs, so a deleted run's id, and its shoe, is never reused):
    {"next": 3, "runs": [{"id": "m1", "date": "2026-11-03", "time": "07:30", "name": "Treadmill run",
               "miles": 5.0, "seconds": 2700},
              {"id": "m2", "date": "2026-11-04", "time": "18:00", "name": "Cross training",
               "kind": "cross", "seconds": 2400}, ...]}

They count toward every total like any other run. With no GPS, the explorer and heatmap skip them.

Cross training stores only its time. It counts as running miles: the time less a 10-minute warm-up,
at 7:30 a mile (so 40 minutes is 4 miles). Its full time still goes into the time totals, and it
never adds miles to a shoe.
"""

import json
import math
import os
import threading
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("RUNNING_DATA_DIR") or HERE).resolve()  # your runs and settings (in the cloud, a mounted bucket)
MANUAL_FILE = DATA / "manual_runs.json"
PREFIX = "manual/"  # a manual run's "file" in the run list is manual/<id>
_lock = threading.Lock()  # the dashboard serves requests on several threads
CROSS_WARMUP = 10 * 60  # seconds of each cross-training session that don't count as miles
CROSS_PACE = 7.5 * 60  # seconds per mile the rest counts at


def cross_miles(seconds):
    """The miles a cross-training session of this many seconds counts as."""
    return round(max(0, seconds - CROSS_WARMUP) / CROSS_PACE, 3)


def _load():
    if MANUAL_FILE.exists():
        data = json.loads(MANUAL_FILE.read_text(encoding="utf-8"))
        data.setdefault("runs", [])
        data.setdefault("next", max([int(r["id"][1:]) for r in data["runs"]] + [0]) + 1)
        return data
    return {"next": 1, "runs": []}


def _save(data):
    tmp = MANUAL_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(MANUAL_FILE)  # all at once, so a crash can't leave half a file


def runs():
    """Every manual run, in the same shape as the dashboard's other runs."""
    with _lock:
        stored = _load()["runs"]
    out = []
    for r in stored:
        run = {"file": PREFIX + r["id"], "date": r["date"], "time": r["time"], "name": r["name"],
               "miles": r.get("miles", 0), "seconds": r["seconds"], "manual": True}
        if r.get("kind") == "cross":
            run.update(miles=cross_miles(r["seconds"]), cross=True)
        out.append(run)
    return out


def get(file):
    """One manual run by its "file" (manual/<id>), or None."""
    return next((r for r in runs() if r["file"] == file), None)


def _clean(request, cross):
    """The run's fields from a request, checked. Returns (fields, None) or (None, error message).
    Cross training (cross=True) has no distance: its miles come from its time."""
    try:
        day = date.fromisoformat(str(request.get("date", "")))
    except ValueError:
        return None, "Pick a date."
    clock = str(request.get("time") or "").strip()
    try:
        hh, mm = (int(p) for p in clock.split(":"))
        if not (0 <= hh < 24 and 0 <= mm < 60):
            raise ValueError
    except ValueError:
        return None, "Pick a start time."
    try:
        seconds = float(request.get("seconds"))
        miles = None if cross else float(request.get("miles"))
    except (TypeError, ValueError):
        return None, "Time must be a number." if cross else "Distance and time must be numbers."
    if not cross and (not math.isfinite(miles) or not 0 < miles <= 200):
        return None, "Distance must be more than 0 miles."
    if not math.isfinite(seconds) or not 0 < seconds <= 48 * 3600:
        return None, "Time must be more than 0, like 45:30 or 1:05:00."
    name = str(request.get("name") or "").strip()[:80] or ("Cross training" if cross else "Manual run")
    fields = {"date": day.isoformat(), "time": f"{hh:02d}:{mm:02d}", "name": name, "seconds": round(seconds)}
    if cross:
        fields["kind"] = "cross"
    else:
        fields["miles"] = round(miles, 3)
    return fields, None


def change(request):
    """Add, edit or remove a manual run. Returns (file of the run, None) or (None, error message)."""
    action = request.get("action")
    with _lock:
        data = _load()
        stored = data["runs"]
        by_id = {r["id"]: r for r in stored}
        rid = str(request.get("file") or "").removeprefix(PREFIX)
        if action == "add":
            fields, error = _clean(request, request.get("kind") == "cross")
            if error:
                return None, error
            rid = f"m{data['next']}"
            data["next"] += 1
            stored.append({"id": rid, **fields})
        elif action == "edit":
            if rid not in by_id:
                return None, "Unknown run."
            fields, error = _clean(request, by_id[rid].get("kind") == "cross")  # a run stays a run
            if error:
                return None, error
            by_id[rid].update(fields)
        elif action == "remove":
            if rid not in by_id:
                return None, "Unknown run."
            data["runs"] = [r for r in stored if r["id"] != rid]
        else:
            return None, "Unknown action."
        _save(data)
    return PREFIX + rid, None
