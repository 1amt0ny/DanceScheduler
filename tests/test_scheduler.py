import csv
import os
import random
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scheduler import Song, DanceClassScheduler, decimal_minutes_to_minutes_seconds
from scheduler_app_drag_n_drop import process_csv

EXAMPLE = os.path.join(ROOT, "Example user Input template.csv")


def example_songs():
    songs = []
    with open(EXAMPLE, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            minutes, seconds, _ = map(int, row["时长"].split(":"))
            songs.append(Song(row["曲名"], round(minutes + seconds / 60, 2), int(row["熟悉度"])))
    return songs


def make_week(songs, seed=0):
    random.seed(seed)
    week = DanceClassScheduler(songs)
    week.generate_schedule()
    return week


class ExampleWeekTest(unittest.TestCase):
    # The schedule is partly random, so check the rules on many weeks
    def setUp(self):
        self.weeks = [make_week(example_songs(), seed) for seed in range(200)]

    def test_each_day_is_about_an_hour(self):
        for week in self.weeks:
            for day in range(7):
                self.assertGreaterEqual(week.total_minutes(day), 58)
                self.assertLessEqual(week.total_minutes(day), 62)

    def test_no_song_repeats_in_a_day(self):
        for week in self.weeks:
            for day in range(7):
                titles = week.song_titles(day)
                self.assertEqual(len(titles), len(set(titles)))

    def test_every_song_gets_at_least_the_plays_it_needs(self):
        for week in self.weeks:
            self.assertEqual(week.unassigned_songs, [])
            for song in week.songs:
                self.assertGreaterEqual(len(song.assigned_days), song.desired_plays)


class SmallAndLargeListTest(unittest.TestCase):
    def test_short_list_plays_each_song_once_a_day(self):
        week = make_week([Song("a", 4, 7), Song("b", 4, 7)])
        for day in range(7):
            self.assertEqual(sorted(week.song_titles(day)), ["a", "b"])

    def test_songs_that_do_not_fit_are_reported(self):
        week = make_week([Song(str(i), 4, 7) for i in range(70)])
        for day in range(7):
            self.assertLessEqual(week.total_minutes(day), 62)
        self.assertEqual(len(week.unassigned_songs), 55)

    def test_song_wanted_more_than_seven_times_is_reported(self):
        week = make_week([Song("a", 4, 9)])
        self.assertEqual(week.unassigned_songs, [("a", 9, 7)])


class ProcessCsvTest(unittest.TestCase):
    def test_example_file_gives_a_full_week(self):
        text = process_csv(EXAMPLE)
        for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"):
            self.assertIn(f"{day} Schedule:", text)
        for song in example_songs():
            self.assertIn(f"{song.title}: played", text)

    def test_song_length_can_be_written_two_ways(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "songs.csv")
            with open(path, "w", encoding="utf-8") as f:
                f.write("曲名,时长,熟悉度\na,4:30:00,7\nb,3:15,7\n")
            text = process_csv(path)
        self.assertIn("a (4.50m", text)
        self.assertIn("b (3.25m", text)

    def test_minutes_and_seconds(self):
        self.assertEqual(decimal_minutes_to_minutes_seconds(60.5), (60, 30))


if __name__ == "__main__":
    unittest.main()
