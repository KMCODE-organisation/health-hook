"""Tests of homeassistant/health_hook/journal.py. Run: python3 -m unittest discover -s tools -p "test_*.py" """
import base64
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "journal", Path(__file__).resolve().parent.parent / "homeassistant" / "health_hook" / "journal.py")
journal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(journal)


def run(func, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        func(*args)
    return json.loads(out.getvalue())


def b64(days, latest=None):
    payload = {"days": days}
    if latest is not None:
        payload["latest"] = latest
    return base64.b64encode(json.dumps(payload).encode()).decode()


NOW = datetime(2026, 3, 31, 12, 0, tzinfo=timezone.utc)


class JournalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = journal.JOURNAL, journal.LATEST
        journal.JOURNAL = str(Path(self.tmp.name) / "journal.jsonl")
        journal.LATEST = str(Path(self.tmp.name) / "latest.json")

    def tearDown(self):
        journal.JOURNAL, journal.LATEST = self.saved
        self.tmp.cleanup()

    def lines(self):
        return [json.loads(line) for line in Path(journal.JOURNAL).read_text().splitlines()]

    def test_add_merges_by_date_latest_wins(self):
        run(journal.add, b64([{"date": "2026-01-02", "steps": 100, "sleep": 7.5}]))
        r = run(journal.add, b64([{"date": "2026-01-02", "steps": 900}, {"date": "2026-01-01", "hrv": 40}]))
        self.assertEqual(r, {"merged_days": 2, "journal_days": 2, "latest_updated": 0})
        self.assertEqual(self.lines(), [
            {"date": "2026-01-01", "hrv": 40},
            {"date": "2026-01-02", "steps": 900, "sleep": 7.5},   # sorted by date, other keys kept
        ])

    def test_add_ignores_non_numbers_and_empty_days(self):
        r = run(journal.add, b64([{"date": "2026-01-01", "steps": None, "x": "a", "ok": True}, {"steps": 3}]))
        self.assertEqual(r["merged_days"], 0)
        self.assertFalse(Path(journal.JOURNAL).exists())

    def test_person_has_its_own_journal(self):
        default = journal.JOURNAL
        journal.set_person("alex")
        try:
            self.assertEqual(Path(journal.JOURNAL).name, "journal_alex.jsonl")
            self.assertEqual(Path(journal.JOURNAL).parent, Path(journal.__file__).resolve().parent)
        finally:
            journal.JOURNAL = default
        with self.assertRaises(SystemExit):
            journal.set_person("../x")

    def test_add_keeps_the_most_recent_sample(self):
        r = run(journal.add, b64([], {"hrv": [40, "2026-03-31T06:00:00Z"], "spo2": ["x", "2026-03-31T06:00:00Z"]}))
        self.assertEqual(r["latest_updated"], 1)
        run(journal.add, b64([], {"hrv": [30, "2026-03-30T06:00:00Z"]}))   # older sample (history): ignored
        latest = json.loads(Path(journal.LATEST).read_text())
        self.assertEqual(latest, {"hrv": {"value": 40, "at": "2026-03-31T06:00:00+00:00"}})

    def summary(self):
        return run(journal.summary, "2026-03-31", "-", NOW)

    def test_summary_latest_measurement_of_the_last_24_hours(self):
        days = [{"date": (date(2026, 3, 31) - timedelta(days=i)).isoformat(), "steps": 1000 * i, "hrv": 40 + i,
                 "sleep": 7 + i / 10} for i in range(0, 10)]
        run(journal.add, b64(days, {"hrv": [35, "2026-03-31T05:00:00Z"]}))
        run(journal.add, b64([], {"hrv": [38, "2026-03-31T07:30:00Z"]}))   # several: the latest one
        m = self.summary()["metrics"]
        self.assertEqual((m["hrv"]["value"], m["hrv"]["measured"]), (38, "4 h ago"))
        self.assertEqual((m["hrv"]["baseline_avg7"], m["hrv"]["baseline_days7"]), (44, 7))   # 30..24
        # daily total: yesterday's complete day, compared with the days before it
        self.assertEqual((m["steps"]["value"], m["steps"]["measured"]), (1000, "yesterday (complete day)"))
        self.assertEqual(m["steps"]["baseline_avg7"], 5000)   # 29..23
        # sleep: last night, even when the previous summary was written today (refreshed twice)
        self.assertEqual((m["sleep"]["value"], m["sleep"]["measured"]), (7, "last night"))

    def test_summary_leaves_out_measurements_older_than_24_hours(self):
        # an old resting heart rate must not look like the current state
        run(journal.add, b64([{"date": "2026-03-20", "resting_heart_rate": 81},
                              {"date": "2026-03-30", "heart_rate_avg": 75, "sleep": 6, "walking_speed": 4}],
                             {"resting_heart_rate": [81, "2026-03-30T11:00:00Z"],
                              "spo2": [97, "2026-03-30T13:00:00Z"]}))
        m = self.summary()["metrics"]
        self.assertEqual(list(m), ["spo2"])   # 23 h old; yesterday's sleep and averages are not part of it
        self.assertEqual(m["spo2"]["measured"], "23 h ago")

    def test_summary_daily_total_today_so_far(self):
        # a calm yesterday and an active today: both are given
        run(journal.add, b64([{"date": "2026-03-30", "steps": 3000}, {"date": "2026-03-31", "steps": 5400,
                                                                       "exercise_time": 69}]))
        m = self.summary()["metrics"]
        self.assertEqual((m["steps"]["value"], m["steps"]["today_so_far"]), (3000, 5400))
        # no total yesterday: today's still counts
        self.assertEqual((m["exercise_time"]["value"], m["exercise_time"]["today_so_far"]), (None, 69))

    def test_summary_baselines_need_enough_days(self):
        days = [{"date": (date(2026, 3, 30) - timedelta(days=i)).isoformat(), "resting_heart_rate": 70}
                for i in range(1, 4)]   # 3 days before the measurement's day
        run(journal.add, b64(days, {"resting_heart_rate": [94, "2026-03-31T11:00:00Z"]}))
        m = self.summary()["metrics"]["resting_heart_rate"]
        self.assertEqual(m["value"], 94)
        self.assertNotIn("baseline_avg7", m)   # 3 days < 4: no comparison

    def test_summary_fingerprint(self):
        run(journal.add, b64([{"date": "2026-03-31", "sleep": 7}]))
        s = self.summary()
        self.assertEqual(self.summary()["fingerprint"], s["fingerprint"])
        run(journal.add, b64([], {"hrv": [40, "2026-03-31T10:00:00Z"]}))
        self.assertNotEqual(self.summary()["fingerprint"], s["fingerprint"])

if __name__ == "__main__":
    unittest.main()
