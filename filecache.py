"""Per-file results (a run's route, its explorer tiles) kept in memory between requests, and saved to a JSON
cache file so a restart doesn't have to read every .fit file again.

In the cloud the run files sit in a mounted Cloud Storage bucket, where every file check is a network round
trip, so asking about 3,400 files on each request took seconds. Here a file is checked once per process:
after that, a request whose runs are the same as last time costs nothing, and a new run means reading only
that run. Synced .fit files never change once they arrive, so a file already in memory isn't checked again.
"""

import json
import threading


def stamp(path):
    """Size and modification time: what tells a changed file from the cached one."""
    info = path.stat()
    return f"{info.st_size}:{int(info.st_mtime)}"


class FileCache:
    """{key: {"stamp", field}} for a list of files, in memory, backed by `file`.

    get(items, read_many) takes [(key, path)] and a function reading many paths at once (returning a result
    per path, None for one it couldn't read), and returns the entries for those files. Safe to call from
    several request threads at once: one builds, the others wait and then share its result."""

    def __init__(self, file, field, label):
        self.file, self.field, self.label = file, field, label
        self.lock = threading.Lock()
        self.keys, self.entries = None, {}

    def get(self, items, read_many):
        keys = tuple(key for key, _ in items)
        with self.lock:
            if keys == self.keys:
                return self.entries
            known, disk, fresh, todo = self.entries, None, {}, []
            for key, path in items:
                if key in known:
                    fresh[key] = known[key]
                    continue
                if disk is None:  # only when a file is new to this process: on the first request, or a new run
                    disk = json.loads(self.file.read_text()) if self.file.exists() else {}
                mark = stamp(path)
                entry = disk.get(key)
                if entry and entry["stamp"] == mark:
                    fresh[key] = entry
                else:
                    todo.append((key, mark, path))
            if todo:
                print(f"Reading {self.label} from {len(todo)} new file(s)...")
                for (key, mark, _), result in zip(todo, read_many([t[2] for t in todo])):
                    if result is not None:
                        fresh[key] = {"stamp": mark, self.field: result}
            before = disk if disk is not None else known
            if todo or fresh.keys() != before.keys():  # save only what changed: a new run, or one removed
                self.file.write_text(json.dumps(fresh, separators=(",", ":")))
            self.keys, self.entries = keys, fresh
            return fresh

    def loaded(self):
        """The entries from the last get(), or None before the first one."""
        return self.entries if self.keys is not None else None
