"""Dance Scheduler: drop in music or videos, see the week, load the USB drive."""
import datetime
import os
import socket
import subprocess
import sys
import threading
import traceback

import bottle

import audio
import drive
import week as rules
from library import Library

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
FOLDER_DAYS = {"en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
               "zh": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]}


def sound_files(paths):
    """Every song or video in what was dropped, looking inside folders too."""
    found = []
    for path in paths:
        if os.path.isdir(path):
            for folder, folders, names in os.walk(path):
                folders[:] = sorted(f for f in folders if not f.startswith("."))
                found += [os.path.join(folder, n) for n in sorted(names)
                          if not n.startswith(".") and n.lower().endswith(audio.SOUND_FILES)]
        elif os.path.isfile(path):
            found.append(path)
    return found


class Api:
    """What the screens can ask for. Every call answers with the whole state."""

    def __init__(self, library):
        self._library = library
        self._lock = threading.RLock()
        self._job = None      # what is running: {"kind": "add" or "load", ...}
        self._report = None   # how the last job ended, until the screen has shown it
        self._window = None

    # --- reading
    def state(self):
        with self._lock:
            d = self._library.data
            return {"songs": [{k: s[k] for k in ("id", "name", "seconds", "kind", "full", "pieces")} for s in d["songs"]],
                    "days": d["days"], "minutes": d["minutes"], "week": d["week"], "stale": d["stale"],
                    "language": d["language"], "left_out": len(rules.left_out(d["songs"], d["week"])),
                    "planned": d["planned"],
                    "lists": [{"id": one["id"], "name": self._library.list_name(one), "songs": one["songs"],
                               "standing": self._library.standing(one)} for one in d["lists"]],
                    "today": datetime.date.today().weekday(), "job": self._job, "report": self._report}

    def drives(self):
        found = drive.find_drives()
        for one in found:
            try:
                one["others"] = drive.other_songs(one["path"])
            except OSError:
                one["others"] = 0
            on_it = drive.label(one["path"])
            with self._lock:
                mine = self._library.list(on_it["list"])
                one["list"] = mine and mine["id"]           # the drive she filled from one of her lists
                one["same"] = bool(mine) and on_it["stamp"] == self._library.stamp(mine)
                if one["same"] and self._library.standing(mine) != "same":
                    self._library.set_loaded(mine["id"], on_it["stamp"])
                one["whole"] = on_it["stamp"] is not None
                one["used"] = on_it["ours"] > 0             # or one with a class or a list that is gone
        return found

    def seen(self):
        self._report = None
        return self.state()

    # --- songs
    def choose(self):
        import webview
        picked = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True)
        return self._add(picked or [])

    def _dropped(self, event):
        files = event.get("dataTransfer", {}).get("files", [])
        self._add([f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")])

    def _add(self, paths):
        with self._lock:
            if self._job or not paths:
                return self.state()
            files = sound_files(paths)
            self._job = {"kind": "add", "done": 0, "total": len(files), "name": ""}
            self._report = None
        threading.Thread(target=self._add_all, args=(files,), daemon=True).start()
        return self.state()

    def _add_all(self, files):
        added, again, failed = [], [], []
        for at, path in enumerate(files):
            name = os.path.basename(path)
            self._job = {"kind": "add", "done": at, "total": len(files), "name": name}
            try:
                song = self._library.prepare(path)  # the slow part, so the screen stays usable
                with self._lock:
                    if song and self._library.keep(song):
                        added.append(song["id"])
                    else:
                        again.append(name)
            except Exception as problem:
                if not isinstance(problem, audio.NoSound):
                    traceback.print_exc()
                failed.append(name)
        with self._lock:
            self._job = None
            self._report = {"kind": "add", "added": added, "again": again, "failed": failed}

    def _change(self, what, *args):
        with self._lock:
            if not (self._job and self._job["kind"] == "load"):
                getattr(self._library, what)(*args)
            return self.state()

    def set_kind(self, song_ids, kind):
        return self._change("set_kind", song_ids, kind)

    def rename(self, song_id, name):
        return self._change("rename", song_id, name)

    def remove(self, song_ids):
        return self._change("remove", song_ids)

    def trim(self, song_id, pieces):
        """Keep only these pieces of a song. The state says trim_failed when it didn't work."""
        try:
            if self._job and self._job["kind"] == "load":
                raise RuntimeError("the drive is being loaded")
            made = self._library.prepare_trim(song_id, pieces)
        except Exception:
            traceback.print_exc()
            return {**self.state(), "trim_failed": True}
        return self._change("keep_trim", song_id, made)

    # --- a list for each USB drive
    def add_list(self):
        return self._change("add_list")

    def rename_list(self, list_id, name):
        return self._change("rename_list", list_id, name)

    def remove_list(self, list_id):
        return self._change("remove_list", list_id)

    def put(self, song_ids, to_list, at=None, from_list=None):
        return self._change("put", song_ids, to_list, at, from_list)

    def take_off(self, song_ids, list_id):
        return self._change("take_off", song_ids, list_id)

    # --- the week
    def set_planned(self, planned):
        return self._change("set_planned", planned)

    def mix(self):
        return self._change("mix")

    def set_days(self, days):
        return self._change("set_days", days)

    def set_minutes(self, minutes):
        return self._change("set_minutes", minutes)

    def move(self, song_id, from_class, to_class):
        return self._change("move", song_id, from_class, to_class)

    def take_out(self, song_id, from_class):
        return self._change("take_out", song_id, from_class)

    def set_language(self, language):
        return self._change("set_language", language)

    # --- the drive
    def load(self, path, one_class):
        """one_class is the number of the class to load, or None for the whole week."""
        target = self._drive_at(path)  # slow on a Mac, so before the lock
        with self._lock:
            lib, names = self._library, FOLDER_DAYS[self._library.data["language"]]
            classes = []
            for at, ids in enumerate(lib.data["week"]):
                if one_class is None or at == one_class:
                    # one class goes straight on the drive, the way she drags files over now
                    folder = None if one_class is not None else f"{at + 1} {names[lib.data['days'][at]]}"
                    classes.append((folder, self._files(ids)))
            return self._start_load(target, classes, {"kind": "load", "one": one_class})

    def load_list(self, path, list_id):
        """Load one of her lists. The songs go straight on the drive, in her order."""
        target = self._drive_at(path)
        with self._lock:
            one = self._library.list(list_id)
            if not one or not one["songs"]:
                return self.state()
            return self._start_load(target, [(None, self._files(one["songs"]))], {"kind": "load", "list": list_id},
                                    self._library.stamp(one))

    def _files(self, ids):
        return [(self._library.song(i)["name"], self._library.path(self._library.song(i))) for i in ids]

    @staticmethod
    def _drive_at(path):
        return next((d for d in drive.find_drives() if d["path"] == path), None)

    def _start_load(self, target, classes, about, stamp=None):
        if self._job:
            return self.state()
        if not target:
            self._report = {**about, "problem": "gone"}
            return self.state()
        self._job, self._report = {**about, "done": 0}, None
        threading.Thread(target=self._load, args=(target, classes, about, stamp), daemon=True).start()
        return self.state()

    def _load(self, target, classes, about, stamp):
        # a class counts in classes, a list counts in songs, so the fan has one fold for each
        size, list_id = len(stamp) if stamp else 1, about.get("list")

        def progress(done):
            self._job = {**about, "done": done * size}

        report, before = dict(about), drive.label(target["path"])["list"]
        try:
            drive.load(target["path"], classes, progress, list_id, stamp)
            report["ejected"] = drive.eject(target)
        except drive.DriveProblem as problem:
            report.update(problem=problem.reason, song=problem.song)
        except Exception:
            traceback.print_exc()
            report["problem"] = "gone"
        with self._lock:
            now = drive.label(target["path"]) if report.get("problem") else {"list": list_id, "stamp": stamp}
            if before and (now["list"] != before or now["stamp"] is None):
                self._library.set_loaded(before, None)  # that list is no longer on this drive
            if list_id and not report.get("problem"):
                self._library.set_loaded(list_id, stamp)
            self._job, self._report = None, report

    def show_drive(self, path):
        if sys.platform == "darwin" and any(d["path"] == path for d in drive.find_drives()):
            subprocess.run(["/usr/bin/open", path])


def pages(library):
    """The screens and her songs, served to the app's own window only."""
    site = bottle.Bottle()

    @site.hook("before_request")
    def only_this_app():
        # a web page in her browser must not reach the songs by pretending to be this address
        if bottle.request.urlparts.hostname not in ("127.0.0.1", "localhost"):
            bottle.abort(403)

    @site.get("/")
    def start():
        return bottle.static_file("index.html", os.path.join(HERE, "ui"))

    @site.get("/song/<song_id:re:[0-9a-f]+>")
    def song(song_id):
        return bottle.static_file(song_id + ".mp3", library.music, mimetype="audio/mpeg")

    @site.get("/<path:path>")
    def file(path):
        return bottle.static_file(path, os.path.join(HERE, "ui"))

    return site


def main():
    import webview
    from webview.dom import DOMEventHandler

    # Python looks up this Mac's name on the network when it starts serving the screens, and macOS then
    # asks her if the app may find devices nearby. The app never needs that, so skip the lookup.
    socket.getfqdn = lambda name="": name or "localhost"

    library = Library()
    api = Api(library)
    window = webview.create_window("Dance Scheduler", pages(library), js_api=api,
                                   width=1280, height=850, min_size=(1080, 700), background_color="#FFFFFF")
    api._window = window

    def ready():
        window.dom.document.events.dragover += DOMEventHandler(lambda e: None, True, True)
        window.dom.document.events.drop += DOMEventHandler(api._dropped, True, True)

    window.events.loaded += ready
    webview.start()


if __name__ == "__main__":
    main()
