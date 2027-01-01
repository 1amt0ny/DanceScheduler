import array
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(APP)
sys.path.insert(0, APP)

import imageio_ffmpeg

import audio
import drive
import main
import week as rules
from library import Library


def ffmpeg(*args):
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", *args], check=True)


def example():
    """The 36 songs of the example file, with the old 1 to 7 rating turned into the three groups."""
    songs = []
    with open(os.path.join(ROOT, "Example user Input template.csv"), newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            minutes, seconds, _ = map(int, row["时长"].split(":"))
            score = int(row["熟悉度"])
            songs.append({"id": row["曲名"], "name": row["曲名"], "seconds": minutes * 60 + seconds,
                          "kind": 0 if score >= 5 else 1 if score >= 3 else 2})
    return songs


def new_songs(count):
    return [{"id": f"n{i}", "name": f"new {i}", "seconds": 250, "kind": rules.NEW} for i in range(count)]


class WeekTest(unittest.TestCase):
    def check(self, songs, days, minutes):
        for turn in range(12):
            week = rules.plan_week(songs, days, minutes, turn)
            by_id = {s["id"]: s for s in songs}
            self.assertEqual(rules.left_out(songs, week), [])
            for one in week:
                self.assertEqual(len(one), len(set(one)))
                self.assertLessEqual(abs(rules.length([by_id[i] for i in one]) - minutes * 60), 120)

    def test_every_song_gets_a_class_even_with_many_new_songs(self):
        for extra in (0, 2, 3, 6):
            self.check(new_songs(extra) + example(), 7, 60)

    def test_fewer_days_and_other_lengths(self):
        for days, minutes in ((5, 60), (6, 45), (3, 90)):
            self.check(example(), days, minutes)

    def test_new_songs_are_in_every_class(self):
        for turn in range(12):
            week = rules.plan_week(example(), 7, 60, turn)
            for song in example():
                if song["kind"] == rules.NEW:
                    self.assertTrue(all(song["id"] in one for one in week))

    def test_songs_kept_apart_stay_out_and_are_not_missed(self):
        apart = [{**song, "id": "x" + song["id"], "kind": rules.APART} for song in new_songs(9)]
        self.assertEqual(rules.plan_week(apart + example(), 7, 60, 3), rules.plan_week(example(), 7, 60, 3))
        self.assertEqual(rules.left_out(apart, [[]]), [])
        self.assertEqual(rules.plan_week(apart, 2), [[], []])

    def test_no_songs_and_one_song(self):
        self.assertEqual(rules.plan_week([], 3), [[], [], []])
        self.assertEqual(rules.plan_week(new_songs(1), 3), [["n0"]] * 3)


class FilesTest(unittest.TestCase):
    """Made-up songs and videos, in a folder that is thrown away."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.files = cls.temp.name
        tone = lambda hz, seconds=5: ("-f", "lavfi", "-i", f"sine={hz}:duration={seconds}")
        picture = ("-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=5")
        at = lambda name: os.path.join(cls.files, name)
        ffmpeg(*tone(300), "-ar", "44100", "-metadata", "title=x", at("歌 one.mp3"))
        ffmpeg(*tone(310), "-ar", "22050", at("slow rate.mp3"))
        ffmpeg(*tone(320), at("phone.m4a"))
        ffmpeg(*picture, *tone(330), "-shortest", at("video.mp4"))
        ffmpeg(*picture, *tone(340), "-shortest", at("iphone.MOV"))
        ffmpeg(*picture, *tone(350), "-shortest", "-c:v", "libvpx", "-c:a", "libopus", at("web.webm"))
        ffmpeg(*picture, at("silent video.mp4"))
        with open(at("not music.mp3"), "wb") as f:
            f.write(b"hello" * 1000)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.home = tempfile.mkdtemp(dir=self.files)
        self.usb = tempfile.mkdtemp(dir=self.files)
        self.lib = Library(self.home)
        self.lib.set_planned(True)

    def add(self, name):
        song = self.lib.prepare(os.path.join(self.files, name))
        return song if song and self.lib.keep(song) else None

    def usb_files(self):
        return sorted(os.path.relpath(os.path.join(d, n), self.usb) for d, _, ns in os.walk(self.usb) for n in ns)


class AudioTest(FilesTest):
    def test_songs_and_videos_become_mp3(self):
        for name in ("歌 one.mp3", "slow rate.mp3", "phone.m4a", "video.mp4", "iphone.MOV", "web.webm"):
            song = self.add(name)
            codec, rate, seconds = audio.look(self.lib.path(song))
            self.assertTrue(codec.startswith("mp3"), name)
            self.assertIn(rate, (44100, 48000), name)
            self.assertAlmostEqual(seconds, 5, delta=.3, msg=name)
            self.assertEqual((song["seconds"], song["name"]), (5, os.path.splitext(name)[0]))

    def test_files_without_music_are_refused_and_leave_nothing(self):
        for name in ("silent video.mp4", "not music.mp3"):
            with self.assertRaises(audio.NoSound):
                self.add(name)
        self.assertEqual(os.listdir(self.lib.music), [])
        self.assertEqual(self.lib.songs, [])


class TrimTest(FilesTest):
    """The test song is ten seconds: two of each note, so what is left can be checked by its pitch."""

    NOTES = (300, 600, 900, 1200, 1500)

    def setUp(self):
        super().setUp()
        source = os.path.join(self.files, "notes.mp3")
        if not os.path.exists(source):
            inputs = [x for hz in self.NOTES for x in ("-f", "lavfi", "-i", f"sine={hz}:duration=2")]
            ffmpeg(*inputs, "-filter_complex", "concat=n=5:v=0:a=1", "-ar", "44100", source)
        self.song = self.add("notes.mp3")

    def pitches(self, song):
        """The note heard in the middle of each second."""
        raw = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-i", self.lib.path(song), "-ac", "1",
                              "-ar", "8000", "-f", "s16le", "-"], stdout=subprocess.PIPE, check=True).stdout
        sound = array.array("h", raw)
        found = []
        for second in range(len(sound) // 8000):
            part = sound[second * 8000 + 2000:second * 8000 + 6000]
            rises = sum(1 for a, b in zip(part, part[1:]) if a < 0 <= b)
            found.append(min(self.NOTES, key=lambda hz: abs(hz - rises * 2)))
        return found

    def trim(self, pieces):
        self.lib.keep_trim(self.song["id"], self.lib.prepare_trim(self.song["id"], pieces))

    def test_start_end_and_middle_are_cut(self):
        self.trim([[2, 4], [6, 8]])
        self.assertEqual(self.song["seconds"], 4)
        self.assertEqual(self.pitches(self.song), [600, 600, 1200, 1200])

    def test_trimming_again_starts_from_the_whole_song(self):
        self.trim([[2, 4]])
        self.trim([[0, 2], [8, 10]])
        self.assertEqual(self.pitches(self.song), [300, 300, 1500, 1500])
        self.assertEqual(len(os.listdir(self.lib.music)), 2)

    def test_using_the_whole_song_again(self):
        self.trim([[2, 4]])
        self.trim([[0, self.song["full"]]])
        self.assertEqual((self.song["seconds"], self.song["pieces"]), (10, None))
        self.assertEqual(self.lib.path(self.song), self.lib.whole(self.song))
        self.assertEqual(len(os.listdir(self.lib.music)), 1)

    def test_the_drive_gets_the_trimmed_song_and_a_restart_keeps_it(self):
        self.trim([[2, 4]])
        again = Library(self.home)
        drive.load(self.usb, [(None, [("x", again.path(again.songs[0]))])])
        self.assertLess(audio.look(os.path.join(self.usb, "01 x.mp3"))[2], 2.2)

    def test_pieces_that_make_no_sense_change_nothing(self):
        for pieces in ([], [[4, 2]], [[0, 5], [4, 8]], [[3, 3]]):
            with self.assertRaises(ValueError):
                self.lib.prepare_trim(self.song["id"], pieces)
        self.assertIsNone(self.song["pieces"])

    def test_a_song_removed_while_it_is_being_trimmed_leaves_nothing(self):
        made = self.lib.prepare_trim(self.song["id"], [[2, 4]])
        self.lib.remove([self.song["id"]])
        self.lib.keep_trim(self.song["id"], made)
        self.assertEqual(os.listdir(self.lib.music), [])


class LibraryTest(FilesTest):
    def test_the_same_file_twice_is_one_song(self):
        self.assertTrue(self.add("phone.m4a"))
        self.assertIsNone(self.add("phone.m4a"))
        self.assertEqual(len(self.lib.songs), 1)

    def test_everything_is_still_there_after_a_restart(self):
        song = self.add("phone.m4a")
        self.lib.rename(song["id"], "  天边\n ")
        self.lib.set_kind([song["id"]], 2)
        self.lib.set_days([0, 2, 4])
        again = Library(self.home)
        self.assertEqual(again.data, self.lib.data)
        self.assertEqual((again.songs[0]["name"], again.data["days"]), ("天边", [0, 2, 4]))

    def test_two_songs_never_share_a_name(self):
        a, b = self.add("phone.m4a"), self.add("video.mp4")
        self.lib.rename(b["id"], "phone")
        self.assertEqual((a["name"], b["name"]), ("phone", "phone 2"))

    def test_a_week_arranged_by_hand_is_kept_when_songs_change(self):
        a = self.add("phone.m4a")
        self.lib.take_out(a["id"], 0)
        mine = [list(one) for one in self.lib.data["week"]]
        b = self.add("video.mp4")
        self.assertEqual(self.lib.data["week"], mine)
        self.assertTrue(self.lib.data["stale"])
        self.lib.mix()
        self.assertTrue(all(b["id"] in one for one in self.lib.data["week"]))
        self.assertFalse(self.lib.data["stale"])

    def test_removing_a_song_takes_it_out_everywhere(self):
        song = self.add("phone.m4a")
        self.lib.remove([song["id"]])
        self.assertEqual(self.lib.data["week"], [[]] * 7)
        self.assertEqual(os.listdir(self.lib.music), [])
        self.assertTrue(os.path.exists(os.path.join(self.files, "phone.m4a")))

    def test_a_damaged_list_is_put_aside_not_written_over(self):
        self.add("phone.m4a")
        with open(self.lib.file, "w") as f:
            f.write("{broken")
        self.assertEqual(Library(self.home).songs, [])
        self.assertTrue([n for n in os.listdir(self.home) if "damaged" in n])


class DriveTest(FilesTest):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.add("phone.m4a"), self.add("video.mp4")
        self.pa, self.pb = self.lib.path(self.a), self.lib.path(self.b)

    def hers(self, name, data=b"mine"):
        path = os.path.join(self.usb, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def test_only_usb_sticks_are_offered_never_a_hard_disk(self):
        gb = 10 ** 9
        stick = {"Internal": False, "BusProtocol": "USB", "WritableVolume": True, "RemovableMedia": True,
                 "FilesystemType": "msdos", "TotalSize": 32 * gb}
        for changes, wanted in [({}, True), ({"TotalSize": 1000 * gb}, True), ({"FilesystemType": "exfat"}, True),
                                ({"BusProtocol": "Secure Digital"}, True), ({"RemovableMedia": False}, True),
                                ({"RemovableMedia": False, "TotalSize": 1000 * gb}, False),
                                ({"RemovableMedia": False, "FilesystemType": "apfs"}, False),
                                ({"RemovableMedia": False, "FilesystemType": "exfat"}, False),
                                ({"Internal": True}, False), ({"BusProtocol": "Disk Image"}, False),
                                ({"WritableVolume": False}, False)]:
            self.assertEqual(drive.is_stick({**stick, **changes}), wanted, changes)
        self.assertFalse(drive.is_stick({}))

    def test_songs_are_numbered_and_written_in_order(self):
        order = []
        drive.load(self.usb, [(None, [("天边", self.pa), ("a/b:c?", self.pb)])], order.append)
        self.assertEqual(self.usb_files(), [drive.NOTE, "01 天边.mp3", "02 a b c.mp3"])
        self.assertEqual(order, [.5, 1])

    def test_loading_again_replaces_only_our_songs(self):
        self.hers("her song.mp3"), self.hers("Photos/x.jpg"), self.hers("1 Monday/keep.mp3")
        drive.load(self.usb, [("1 Monday", [("one", self.pa)]), ("2 Tuesday", [("two", self.pb)])])
        self.assertEqual(drive.other_songs(self.usb), 2)
        drive.load(self.usb, [(None, [("three", self.pb)])])
        self.assertEqual(self.usb_files(), [drive.NOTE, "01 three.mp3", "1 Monday/keep.mp3", "Photos/x.jpg", "her song.mp3"])
        self.assertFalse(os.path.exists(os.path.join(self.usb, "2 Tuesday")))

    def test_a_file_with_the_same_name_is_kept(self):
        self.hers("01 one.mp3")
        drive.load(self.usb, [(None, [("one", self.pa)])])
        with open(os.path.join(self.usb, "01 one.mp3"), "rb") as f:
            self.assertEqual(f.read(), b"mine")

    def test_a_strange_note_can_not_delete_other_files(self):
        self.hers("her song.mp3")
        outside = os.path.join(self.files, "outside.mp3")
        with open(outside, "wb") as f:
            f.write(b"mine")
        os.symlink(self.files, os.path.join(self.usb, "link"))
        for path in ("../" + os.path.basename(self.files) + "/outside.mp3", outside, "link/outside.mp3", "../outside.mp3"):
            with open(os.path.join(self.usb, drive.NOTE), "w") as f:
                json.dump({"files": [{"path": path, "size": 4}]}, f)
            drive.load(self.usb, [(None, [("one", self.pa)])])
            self.assertTrue(os.path.exists(outside), path)
        self.assertIn("her song.mp3", self.usb_files())

    def test_a_missing_song_or_drive_is_told_before_anything_changes(self):
        drive.load(self.usb, [(None, [("one", self.pa)])])
        before = self.usb_files()
        with self.assertRaises(drive.DriveProblem) as problem:
            drive.load(self.usb, [(None, [("two", self.pa + "x")])])
        self.assertEqual((problem.exception.reason, problem.exception.song, self.usb_files()), ("missing", "two", before))
        with self.assertRaises(drive.DriveProblem) as problem:
            drive.load(self.usb + "x", [(None, [("one", self.pa)])])
        self.assertEqual(problem.exception.reason, "gone")


class ListsTest(FilesTest):
    """The week switched off: she makes a list for each USB drive."""

    def setUp(self):
        super().setUp()
        self.lib.set_planned(False)
        self.a, self.b, self.c = (self.add(n)["id"] for n in ("phone.m4a", "video.mp4", "web.webm"))
        self.lib.add_list()
        self.one, self.two = self.lib.data["lists"]

    def names(self, *lists):
        return [self.lib.list_name(one) for one in lists or self.lib.data["lists"]]

    def test_a_new_app_starts_without_the_week_and_with_one_drive(self):
        fresh = Library(tempfile.mkdtemp(dir=self.files))
        self.assertFalse(fresh.data["planned"])
        self.assertEqual([one["songs"] for one in fresh.data["lists"]], [[]])

    def test_the_week_stays_on_for_someone_who_used_the_first_version(self):
        self.lib.set_kind([self.a], 0), self.lib.set_kind([self.b], 1), self.lib.set_kind([self.c], 2)
        old = {k: v for k, v in self.lib.data.items() if k not in ("planned", "lists")}
        with open(self.lib.file, "w", encoding="utf-8") as f:
            json.dump(old, f)
        again = Library(self.home)
        self.assertEqual({k: again.data[k] for k in old}, old)
        self.assertTrue(again.data["planned"])
        self.assertEqual(self.names(*again.data["lists"]), ["Drive 1"])

    def test_songs_added_without_the_week_stay_out_of_it(self):
        self.assertEqual(self.lib.song(self.a)["kind"], rules.APART)
        self.assertEqual(self.lib.data["week"], [[]] * 7)
        self.lib.set_kind([self.a], rules.NEW)
        self.assertEqual(self.lib.data["week"], [[self.a]] * 7)
        self.lib.set_kind([self.a], rules.APART)
        self.assertEqual(self.lib.data["week"], [[]] * 7)

    def test_a_week_arranged_by_hand_is_not_disturbed_by_songs_outside_it(self):
        self.lib.set_kind([self.a], rules.NEW), self.lib.set_kind([self.b], rules.NEW)
        self.lib.take_out(self.a, 0)
        self.add("iphone.MOV")
        self.lib.remove([self.c])
        self.assertFalse(self.lib.data["stale"])
        self.lib.set_kind([self.b], rules.APART)
        self.assertEqual(self.lib.data["week"], [[]] + [[self.a]] * 6)

    def test_songs_go_where_she_drops_them(self):
        lib, one, two = self.lib, self.one, self.two
        for song in (self.a, self.b, self.c):
            lib.put([song], one["id"])
        self.assertEqual(one["songs"], [self.a, self.b, self.c])
        lib.put([self.a], one["id"], 2)
        self.assertEqual(one["songs"], [self.b, self.a, self.c])
        lib.put([self.c], one["id"], 0)
        self.assertEqual(one["songs"], [self.c, self.b, self.a])
        lib.put([self.c], one["id"], 1)  # right after itself is where it was
        self.assertEqual(one["songs"], [self.c, self.b, self.a])
        lib.put([self.c], one["id"], 3)
        self.assertEqual(one["songs"], [self.b, self.a, self.c])
        lib.put([self.a], two["id"])
        self.assertEqual((one["songs"], two["songs"]), ([self.b, self.a, self.c], [self.a]))
        lib.put([self.b], two["id"], 0, one["id"])
        self.assertEqual((one["songs"], two["songs"]), ([self.a, self.c], [self.b, self.a]))
        lib.put([self.a], two["id"], 0, one["id"])  # it was on both
        self.assertEqual((one["songs"], two["songs"]), ([self.c], [self.a, self.b]))
        lib.take_off([self.c], one["id"])
        self.assertEqual((one["songs"], Library(self.home).data["lists"]), ([], lib.data["lists"]))

    def test_several_songs_go_on_and_off_together(self):
        lib, one, two = self.lib, self.one, self.two
        lib.put([self.c, self.a, self.b], one["id"])
        self.assertEqual(one["songs"], [self.c, self.a, self.b])  # in the order she picked them
        lib.put([self.c, self.a], one["id"], 3)
        self.assertEqual(one["songs"], [self.b, self.c, self.a])
        lib.put([self.b, self.a], one["id"], 1)  # around the place where they land
        self.assertEqual(one["songs"], [self.b, self.a, self.c])
        lib.put([self.a, self.b, self.a], two["id"], 0, one["id"])
        self.assertEqual((one["songs"], two["songs"]), ([self.c], [self.a, self.b]))
        lib.take_off([self.a, self.b, self.c], two["id"])
        self.assertEqual((one["songs"], two["songs"]), ([self.c], []))
        lib.put(["gone", self.a], two["id"])
        lib.put([], two["id"])
        self.assertEqual(Library(self.home).list(two["id"])["songs"], [self.a])

    def test_several_songs_change_and_go_together(self):
        lib, one = self.lib, self.one
        lib.set_kind([self.a, self.b], rules.NEW)
        self.assertEqual([lib.song(i)["kind"] for i in (self.a, self.b, self.c)], [rules.NEW, rules.NEW, rules.APART])
        self.assertTrue(all(set(day) == {self.a, self.b} for day in lib.data["week"]))
        lib.put([self.a, self.b, self.c], one["id"])
        files = [lib.path(lib.song(i)) for i in (self.a, self.c)]
        lib.remove([self.a, self.c, "gone"])
        self.assertEqual([s["id"] for s in Library(self.home).songs], [self.b])
        self.assertEqual((one["songs"], lib.data["week"]), ([self.b], [[self.b]] * 7))
        self.assertFalse(any(os.path.exists(f) for f in files))
        self.assertTrue(os.path.exists(lib.path(lib.song(self.b))))

    def test_removing_a_song_takes_it_off_every_drive(self):
        self.lib.put([self.a], self.one["id"]), self.lib.put([self.a], self.two["id"]), self.lib.put([self.b], self.two["id"])
        self.lib.remove([self.a])
        self.assertEqual((self.one["songs"], self.two["songs"]), ([], [self.b]))

    def test_drive_names(self):
        lib = self.lib
        self.assertEqual(self.names(), ["Drive 1", "Drive 2"])
        lib.rename_list(self.one["id"], " Tuesday  class ")
        lib.rename_list(self.two["id"], "Tuesday class")
        self.assertEqual(self.names(), ["Tuesday class", "Tuesday class (2)"])
        lib.rename_list(self.two["id"], "Drive 1")
        self.assertEqual(self.names(), ["Tuesday class", "Drive 1 (2)"])
        lib.rename_list(self.two["id"], "Drive 2"), lib.rename_list(self.one["id"], "  ")
        lib.set_language("zh")
        self.assertEqual(self.names(), ["Tuesday class", "2 号U盘"])
        lib.add_list()
        self.assertEqual(self.names()[2], "3 号U盘")

    def test_the_last_drive_stays(self):
        self.lib.remove_list(self.one["id"]), self.lib.remove_list(self.two["id"])
        self.assertEqual(self.names(), ["Drive 2"])

    def test_a_drive_is_changed_by_order_and_trims_but_not_by_a_new_name(self):
        lib, one = self.lib, self.one
        lib.put([self.a], one["id"]), lib.put([self.b], one["id"])
        self.assertEqual(lib.standing(one), "never")
        lib.set_loaded(one["id"], lib.stamp(one))
        lib.rename(self.a, "another name")
        self.assertEqual(lib.standing(one), "same")
        lib.put([self.b], one["id"], 0)
        self.assertEqual(lib.standing(one), "changed")
        lib.put([self.b], one["id"])
        self.assertEqual(lib.standing(one), "same")
        lib.keep_trim(self.a, lib.prepare_trim(self.a, [[1, 3]]))
        self.assertEqual(lib.standing(one), "changed")


class SticksTest(FilesTest):
    """Loading her lists on pretend USB drives, through the same calls the screens make."""

    def setUp(self):
        super().setUp()
        self.sticks = tempfile.mkdtemp(dir=self.files)
        os.environ["DANCE_SCHEDULER_DRIVES"] = self.sticks
        self.addCleanup(os.environ.pop, "DANCE_SCHEDULER_DRIVES")
        self.lib.set_planned(False)
        self.a, self.b, self.c = (self.add(n)["id"] for n in ("phone.m4a", "video.mp4", "web.webm"))
        self.lib.add_list()
        self.one, self.two = (one["id"] for one in self.lib.data["lists"])
        self.lib.put([self.a], self.one), self.lib.put([self.b], self.one), self.lib.put([self.c], self.two)
        self.api = main.Api(self.lib)

    def stick(self, name):
        path = os.path.join(self.sticks, name)
        os.makedirs(path, exist_ok=True)
        return path

    def wait(self):
        for _ in range(500):
            if not self.api._job:
                return self.api._report
            time.sleep(.01)
        self.fail("it never finished")

    def look(self, name):
        found = next(d for d in self.api.drives() if d["name"] == name)
        return found["list"], found["same"], found["whole"], found["used"]

    def standing(self):
        return [one["standing"] for one in self.api.state()["lists"]]

    def test_a_drive_is_known_when_it_comes_back(self):
        x = self.stick("X")
        self.assertEqual(self.look("X"), (None, False, False, False))
        self.api.load_list(x, self.one)
        self.assertEqual(self.wait(), {"kind": "load", "list": self.one, "ejected": True})
        self.assertEqual(sorted(n for n in os.listdir(x) if n != drive.NOTE), ["01 phone.mp3", "02 video.mp3"])
        self.assertEqual((self.look("X"), self.standing()), ((self.one, True, True, True), ["same", "never"]))
        self.api.put([self.b], self.one, 0)
        self.assertEqual((self.look("X"), self.standing()), ((self.one, False, True, True), ["changed", "never"]))
        self.api = main.Api(Library(self.home))  # the next day
        self.assertEqual((self.look("X"), self.standing()), ((self.one, False, True, True), ["changed", "never"]))

    def test_turning_a_drive_into_another_one(self):
        x = self.stick("X")
        self.api.load_list(x, self.one), self.wait()
        self.api.load_list(x, self.two), self.wait()
        self.assertEqual((self.look("X"), self.standing()), ((self.two, True, True, True), ["never", "same"]))
        self.assertEqual(sorted(n for n in os.listdir(x) if n != drive.NOTE), ["01 web.mp3"])

    def test_a_class_on_her_drive_makes_it_an_ordinary_one(self):
        x = self.stick("X")
        self.api.load_list(x, self.one), self.wait()
        self.lib.set_kind([self.c], rules.NEW)
        self.api.load(x, 0), self.wait()
        self.assertEqual((self.look("X"), self.standing()), ((None, False, False, True), ["never", "never"]))

    def test_a_drive_of_a_list_that_is_gone_or_from_another_mac(self):
        x = self.stick("X")
        self.api.load_list(x, self.one), self.wait()
        self.api.remove_list(self.one)
        self.assertEqual(self.look("X"), (None, False, True, True))

    def test_songs_deleted_from_the_drive_are_noticed(self):
        x = self.stick("X")
        self.api.load_list(x, self.one), self.wait()
        os.remove(os.path.join(x, "02 video.mp3"))
        self.assertEqual(self.look("X"), (self.one, False, False, True))

    def test_a_load_that_is_cut_short_never_looks_finished(self):
        x = self.stick("X")
        self.api.load_list(x, self.one), self.wait()

        def pulled_out(done):
            raise OSError("unplugged")
        with self.assertRaises(drive.DriveProblem):
            drive.load(x, [(None, self.api._files([self.a, self.b]))], pulled_out, self.one, ["x"])
        self.assertEqual(self.look("X"), (self.one, False, False, True))

    def test_a_missing_song_leaves_the_drive_and_its_state_alone(self):
        x = self.stick("X")
        self.api.load_list(x, self.one), self.wait()
        os.remove(self.lib.path(self.lib.song(self.c)))
        self.api.load_list(x, self.two)
        report = self.wait()
        self.assertEqual((report["problem"], report["song"]), ("missing", "web"))
        self.assertEqual((self.look("X"), self.standing()), ((self.one, True, True, True), ["same", "never"]))

    def test_a_drive_that_is_gone(self):
        self.api.load_list(os.path.join(self.sticks, "none"), self.one)
        self.assertEqual(self.wait()["problem"], "gone")

    def test_a_strange_note_is_an_ordinary_drive(self):
        x = self.stick("X")
        for note in ("[]", "3", '{"list": {"a": 1}, "files": 3}', '{"list": ["x"], "stamp": 4, "files": [1]}', "{"):
            with open(os.path.join(x, drive.NOTE), "w") as f:
                f.write(note)
            self.assertIsNone(self.look("X")[0], note)
            self.api.load_list(x, self.one)
            self.assertNotIn("problem", self.wait(), note)
            os.remove(os.path.join(x, "01 phone.mp3")), os.remove(os.path.join(x, "02 video.mp3"))

    def test_nothing_changes_while_a_drive_is_being_loaded(self):
        self.api._job = {"kind": "load", "list": self.one, "done": 0}
        for call in (lambda: self.api.put([self.c], self.one), lambda: self.api.set_planned(True), self.api.add_list,
                     lambda: self.api.remove_list(self.two), lambda: self.api.take_off([self.a], self.one)):
            before = json.dumps(self.lib.data)
            call()
            self.assertEqual(json.dumps(self.lib.data), before)


if __name__ == "__main__":
    unittest.main()
