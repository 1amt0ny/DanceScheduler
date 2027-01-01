"""Her songs and her week, kept in one folder on the Mac."""
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import uuid

import audio
import week as rules

DAY_COUNT = 7
DRIVE_NAMES = {"en": "Drive {}", "zh": "{} 号U盘"}


def default_home():
    if os.environ.get("DANCE_SCHEDULER_HOME"):
        return os.environ["DANCE_SCHEDULER_HOME"]
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/Dance Scheduler")
    return os.path.expanduser("~/.local/share/dance-scheduler")


def tidy_name(text):
    text = unicodedata.normalize("NFC", text)
    text = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in text)
    return re.sub(r"\s+", " ", text).strip()[:80]


def fingerprint(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class Library:
    def __init__(self, home=None):
        self.home = home or default_home()
        self.music = os.path.join(self.home, "Music")
        self.file = os.path.join(self.home, "library.json")
        os.makedirs(self.music, exist_ok=True)
        self.data = {"songs": [], "days": list(range(DAY_COUNT)), "minutes": 60, "turn": 0,
                     "week": [[] for _ in range(DAY_COUNT)], "edited": False, "stale": False, "language": "en",
                     "planned": False, "lists": [self._new_list(1)]}
        self._read()

    # --- keeping it on disk
    def _read(self):
        if not os.path.exists(self.file):
            return
        try:
            with open(self.file, encoding="utf-8") as f:
                saved = json.load(f)
            known = {s["id"] for s in saved["songs"]}
            if len(saved["week"]) != len(saved["days"]) or any(i not in known for one in saved["week"] for i in one):
                raise ValueError("the week doesn't match the songs")
            # version 2.0.0 always had the week, so someone who used it keeps it
            saved.setdefault("planned", bool(saved["songs"]))
            saved["lists"] = [{**one, "songs": [i for i in one["songs"] if i in known]}
                              for one in saved.get("lists", [])] or self.data["lists"]
            self.data.update(saved)
        except (ValueError, KeyError, TypeError):
            # never lose her list: put the damaged file aside instead of writing over it
            os.replace(self.file, self.file + time.strftime(".damaged-%Y%m%d-%H%M%S"))

    def save(self):
        partial = self.file + ".part"
        with open(partial, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(partial, self.file)

    # --- songs
    @property
    def songs(self):
        return self.data["songs"]

    def song(self, song_id):
        return next(s for s in self.songs if s["id"] == song_id)

    def path(self, song):
        """The MP3 that goes on the drive: the trimmed one when she trimmed it."""
        return os.path.join(self.music, song["trimmed"]) if song["trimmed"] else self.whole(song)

    def whole(self, song):
        """The whole song, which stays as it was so she can always trim again."""
        return os.path.join(self.music, song["id"] + ".mp3")

    def _free_name(self, name, but=None):
        taken = {s["name"] for s in self.songs if s["id"] != but}
        free, number = name, 2
        while free in taken:
            free, number = f"{name} {number}", number + 1
        return free

    def prepare(self, source):
        """Make the MP3 for a song or video. Returns None when it is already in the list."""
        mark = fingerprint(source)
        if any(s["mark"] == mark for s in list(self.songs)):
            return None
        song = {"id": uuid.uuid4().hex, "kind": rules.NEW if self.data["planned"] else rules.APART, "mark": mark}
        song["full"] = round(audio.make_mp3(source, self.whole(song)), 2)
        song.update(seconds=round(song["full"]), pieces=None, trimmed=None)
        song["name"] = tidy_name(os.path.splitext(os.path.basename(source))[0]) or "Song"
        return song

    def keep(self, song):
        """Put a prepared song at the top of the list. False when it got there first another way."""
        if any(s["mark"] == song["mark"] for s in self.songs):
            os.remove(self.whole(song))
            return False
        song["name"] = self._free_name(song["name"])
        self.songs.insert(0, song)
        self._songs_changed(song["kind"])
        return True

    def set_kind(self, song_ids, kind):
        if kind not in (rules.NEW, rules.PRACTICING, rules.KNOWN, rules.APART):
            raise ValueError(kind)
        songs = [song for song in self.songs if song["id"] in song_ids and song["kind"] != kind]
        if songs:
            before = [song["kind"] for song in songs]
            for song in songs:
                song["kind"] = kind
            if kind == rules.APART:
                self._out_of_the_week(song_ids)
            self._songs_changed(kind, *before)

    def rename(self, song_id, name):
        name = tidy_name(name)
        if name:
            self.song(song_id)["name"] = self._free_name(name, but=song_id)
            self.save()

    def remove(self, song_ids):
        gone = [song for song in self.songs if song["id"] in song_ids]
        self.data["songs"] = [song for song in self.songs if song not in gone]
        self._out_of_the_week(song_ids)
        for one in self.data["lists"]:
            one["songs"] = [i for i in one["songs"] if i not in song_ids]
        self._songs_changed(*(song["kind"] for song in gone))
        for file in {file for song in gone for file in (self.whole(song), self.path(song))}:
            if os.path.exists(file):
                os.remove(file)

    # --- trimming
    def prepare_trim(self, song_id, pieces):
        """Make the trimmed MP3. pieces are the parts to keep, [from, to] in seconds. The song isn't changed yet."""
        song = self.song(song_id)
        pieces = [[max(0.0, round(float(a), 2)), min(song["full"], round(float(b), 2))] for a, b in pieces]
        ends = [x for piece in pieces for x in piece]
        if not pieces or ends != sorted(ends) or any(b - a < 0.1 for a, b in pieces):
            raise ValueError(pieces)
        if pieces == [[0.0, song["full"]]]:
            return {"pieces": None, "trimmed": None, "seconds": round(song["full"])}
        file = f"{song_id}-{uuid.uuid4().hex[:8]}.mp3"
        seconds = audio.cut(self.whole(song), os.path.join(self.music, file), pieces)
        return {"pieces": pieces, "trimmed": file, "seconds": round(seconds)}

    def keep_trim(self, song_id, trim):
        song = next((s for s in self.songs if s["id"] == song_id), None)
        old = song and song["trimmed"] and self.path(song)
        if song:
            song.update(trim)
            self._songs_changed(song["kind"])
        elif trim["trimmed"]:  # the song was removed in the meantime
            old = os.path.join(self.music, trim["trimmed"])
        if old and os.path.exists(old):
            os.remove(old)

    # --- the week
    def set_planned(self, planned):
        """With the week she plans classes. Without it she only fills her own USB drives."""
        self.data["planned"] = bool(planned)
        self.save()

    def _out_of_the_week(self, song_ids):
        self.data["week"] = [[i for i in one if i not in song_ids] for one in self.data["week"]]

    def _songs_changed(self, *kinds):
        # A week she arranged by hand is hers: leave it, and let her choose when to mix again
        if all(kind == rules.APART for kind in kinds):
            self.save()
        elif self.data["edited"]:
            self.data["stale"] = True
            self.save()
        else:
            self.mix(self.data["turn"])

    def mix(self, turn=None):
        d = self.data
        d["turn"] = d["turn"] + 1 if turn is None else turn
        d["week"] = rules.plan_week(self.songs, len(d["days"]), d["minutes"], d["turn"])
        d["edited"] = d["stale"] = False
        self.save()

    def set_days(self, days):
        days = sorted({int(x) for x in days if 0 <= int(x) < DAY_COUNT})
        if days and days != self.data["days"]:
            self.data["days"] = days
            self.mix(self.data["turn"])

    def set_minutes(self, minutes):
        if minutes in (45, 60, 90) and minutes != self.data["minutes"]:
            self.data["minutes"] = minutes
            self.mix(self.data["turn"])

    def move(self, song_id, from_class, to_class):
        week = self.data["week"]
        if song_id not in week[from_class] or song_id in week[to_class]:
            return
        week[from_class].remove(song_id)
        week[to_class].append(song_id)
        week[to_class].sort(key=lambda i: self.song(i)["kind"])
        self.data["edited"] = True
        self.save()

    def take_out(self, song_id, from_class):
        if song_id in self.data["week"][from_class]:
            self.data["week"][from_class].remove(song_id)
            self.data["edited"] = True
            self.save()

    def set_language(self, language):
        if language in ("en", "zh"):
            self.data["language"] = language
            self.save()

    # --- a list of songs for each USB drive
    @staticmethod
    def _new_list(number):
        # the id also goes on the USB drive, so the app knows the drive when it is plugged in again
        return {"id": uuid.uuid4().hex, "number": number, "name": "", "songs": [], "loaded": None}

    def list(self, list_id):
        return next((one for one in self.data["lists"] if one["id"] == list_id), None)

    def list_name(self, one):
        return one["name"] or DRIVE_NAMES[self.data["language"]].format(one["number"])

    def stamp(self, one):
        """What a drive holds once this list is on it. A trim gives a song another file, so it changes the stamp."""
        return [os.path.basename(self.path(self.song(i))) for i in one["songs"]]

    def standing(self, one):
        """never, same or changed: whether the drive still matches this list."""
        return "never" if one["loaded"] is None else "same" if one["loaded"] == self.stamp(one) else "changed"

    def add_list(self):
        self.data["lists"].append(self._new_list(max(one["number"] for one in self.data["lists"]) + 1))
        self.save()

    def rename_list(self, list_id, name):
        one, name = self.list(list_id), tidy_name(name)[:24].strip()
        if not one or not name or name == self.list_name(one):
            return
        if name in (words.format(one["number"]) for words in DRIVE_NAMES.values()):
            name = ""  # its own number again, which follows the language
        taken = {n for other in self.data["lists"] if other is not one
                 for n in (other["name"], *(words.format(other["number"]) for words in DRIVE_NAMES.values()))}
        free, number = name, 2
        while free and free in taken:
            free, number = f"{name} ({number})", number + 1
        one["name"] = free
        self.save()

    def remove_list(self, list_id):
        one = self.list(list_id)
        if one and len(self.data["lists"]) > 1:
            self.data["lists"].remove(one)
            self.save()

    def put(self, song_ids, to_list, at=None, from_list=None):
        """Put songs on a drive's list, in this order, before place at or at the end.
        They leave from_list, or just move within one list."""
        one, old = self.list(to_list), self.list(from_list)
        known = {song["id"] for song in self.songs}
        ids = [i for i in dict.fromkeys(song_ids) if i in known]
        if not one or not ids:
            return
        at = len(one["songs"]) if at is None else max(0, min(int(at), len(one["songs"])))
        at -= sum(i in ids for i in one["songs"][:at])
        for each in (one, old):
            if each:
                each["songs"] = [i for i in each["songs"] if i not in ids]
        one["songs"][at:at] = ids
        self.save()

    def take_off(self, song_ids, list_id):
        one = self.list(list_id)
        if one:
            one["songs"] = [i for i in one["songs"] if i not in song_ids]
            self.save()

    def set_loaded(self, list_id, stamp):
        one = self.list(list_id)
        if one:
            one["loaded"] = stamp
            self.save()
