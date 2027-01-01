"""Put classes on a USB drive, in order, and leave everything else on it alone."""
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys

BIGGEST_FIXED_STICK = 300 * 10 ** 9
NOTE = ".dance-scheduler.json"  # remembers which files on the drive are ours
SOUND = (".mp3", ".wav", ".wma", ".m4a", ".aac", ".flac", ".ogg")


class DriveProblem(Exception):
    """reason is one of: gone, full, locked, missing. A missing one says which song."""

    def __init__(self, reason, song=None):
        super().__init__(reason)
        self.reason, self.song = reason, song


# --- finding drives
def _diskutil(*args):
    done = subprocess.run(["/usr/sbin/diskutil", *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return done.stdout if done.returncode == 0 else b""


def is_stick(info):
    """True for a USB stick or card. Never the Mac's own disk, a disk image, a network folder or a hard disk."""
    if info.get("Internal") or info.get("BusProtocol") not in ("USB", "Secure Digital"):
        return False
    # Hard disks are USB too, but macOS calls them fixed. A few sticks are called that as well,
    # so a fixed one only counts when it is small and FAT32, which is what a speaker can read.
    if not info.get("RemovableMedia") and (info.get("FilesystemType") != "msdos"
                                           or info.get("TotalSize", BIGGEST_FIXED_STICK) >= BIGGEST_FIXED_STICK):
        return False
    return bool(info.get("WritableVolume", info.get("Writable", False)))


def _mac_drives():
    drives = []
    for name in sorted(os.listdir("/Volumes")):
        path = os.path.join("/Volumes", name)
        if os.path.islink(path) or not os.path.ismount(path):
            continue
        try:
            info = plistlib.loads(_diskutil("info", "-plist", path))
        except Exception:
            continue
        if not is_stick(info):
            continue
        drives.append({"path": path, "name": info.get("VolumeName") or name,
                       "fat": info.get("FilesystemType") == "msdos", "disk": info.get("ParentWholeDisk", "")})
    return drives


def find_drives():
    practice = os.environ.get("DANCE_SCHEDULER_DRIVES")  # a folder of pretend drives, for testing
    if practice:
        return [{"path": os.path.join(practice, n), "name": n, "fat": True, "disk": ""}
                for n in sorted(os.listdir(practice)) if os.path.isdir(os.path.join(practice, n))]
    return _mac_drives() if sys.platform == "darwin" else []


def eject(drive):
    """True when the drive is safe to unplug."""
    if not drive["disk"]:
        return bool(os.environ.get("DANCE_SCHEDULER_DRIVES"))
    done = subprocess.run(["/usr/sbin/diskutil", "eject", drive["disk"]],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return done.returncode == 0


# --- names
def safe_name(text):
    """A name every USB drive accepts."""
    text = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text[:60].strip(" .") or "Song"


# --- what is ours
def _note(root):
    try:
        with open(os.path.join(root, NOTE), encoding="utf-8") as f:
            note = json.load(f)
        return note if isinstance(note, dict) else {}
    except (OSError, ValueError):
        return {}


def _ours(root):
    """The files an earlier load put on the drive. The note is only trusted for plain MP3 paths inside it."""
    try:
        listed = _note(root)["files"]
        files = []
        for item in listed:
            parts = item["path"].split("/")
            if len(parts) > 2 or any(p in ("", ".", "..") or "\\" in p for p in parts) or not parts[-1].endswith(".mp3"):
                continue
            path = os.path.join(root, *parts)
            folder_ok = not os.path.islink(os.path.dirname(path)) or len(parts) == 1
            if folder_ok and os.path.isfile(path) and not os.path.islink(path) and os.path.getsize(path) == item["size"]:
                files.append(path)
        return files
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def label(root):
    """Which of her lists is on the drive, and its stamp. No stamp when songs are missing or a load was cut short."""
    note, ours = _note(root), _ours(root)
    whole = isinstance(note.get("files"), list) and len(ours) == len(note["files"])
    list_id = note.get("list")
    return {"list": list_id if isinstance(list_id, str) else None, "stamp": note.get("stamp") if whole else None, "ours": len(ours)}


def other_songs(root):
    """How many songs on the drive are not ours. The speaker may play those too."""
    ours, count = set(_ours(root)), 0
    for folder, folders, files in os.walk(root):
        folders[:] = [f for f in folders if not f.startswith(".")]
        for name in files:
            if name.lower().endswith(SOUND) and not name.startswith(".") and os.path.join(folder, name) not in ours:
                count += 1
    return count


def _write_note(root, files, more):
    with open(os.path.join(root, NOTE), "w", encoding="utf-8") as f:
        json.dump({"files": files, **more}, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())


def _drop_shadow(path):
    # macOS can leave a "._name.mp3" next to a file on a USB drive, and a basic player tries to play it
    shadow = os.path.join(os.path.dirname(path), "._" + os.path.basename(path))
    if os.path.isfile(shadow):
        os.remove(shadow)


def load(root, classes, progress=lambda done: None, list_id=None, stamp=None):
    """Copy classes to the drive. classes is a list of (folder name or None, [(song name, mp3 path)]).

    Songs are numbered and also written one after another, because some players go by name
    and others by the order the files were written. progress gets the number of classes done, such as 2.4.
    list_id and stamp are written on the drive when it holds one of her lists, so it is known next time.
    """
    try:
        for _, songs in classes:
            for name, source in songs:
                if not os.path.isfile(source):
                    raise DriveProblem("missing", name)
        if not os.path.isdir(root):
            raise DriveProblem("gone")
        old = _ours(root)
        need = sum(os.path.getsize(source) + 65536 for _, songs in classes for _, source in songs)
        if shutil.disk_usage(root).free + sum(os.path.getsize(p) for p in old) < need + (1 << 20):
            raise DriveProblem("full")
        for path in old:
            os.remove(path)
            _drop_shadow(path)
        for folder in {os.path.dirname(p) for p in old} - {root}:
            if not [n for n in os.listdir(folder) if n != ".DS_Store"]:
                shutil.rmtree(folder)
        written, more = [], {"list": list_id} if list_id else {}
        _write_note(root, written, more)
        for at, (folder, songs) in enumerate(classes):
            place = os.path.join(root, folder) if folder else root
            os.makedirs(place, exist_ok=True)
            for number, (name, source) in enumerate(songs, 1):
                file = f"{number:02d} {safe_name(name)}.mp3"
                target = os.path.join(place, file)
                while os.path.exists(target):  # someone else's file has this name: keep theirs
                    file = file[:-4] + "_.mp3"
                    target = os.path.join(place, file)
                with open(source, "rb") as a, open(target, "xb") as b:
                    shutil.copyfileobj(a, b, 1 << 20)
                    b.flush()
                    os.fsync(b.fileno())
                size = os.path.getsize(target)
                if size != os.path.getsize(source):
                    raise DriveProblem("gone")
                _drop_shadow(target)
                written.append({"path": f"{folder}/{file}" if folder else file, "size": size})
                _write_note(root, written, more)
                progress(at + number / len(songs))
            if folder:
                _drop_shadow(place)
        if list_id:  # only now, so a load that was cut short never looks finished
            _write_note(root, written, {**more, "stamp": stamp})
        _drop_shadow(os.path.join(root, NOTE))
    except OSError as problem:
        if problem.errno == 28:
            raise DriveProblem("full")
        if problem.errno in (13, 30):
            raise DriveProblem("locked")
        raise DriveProblem("gone")
