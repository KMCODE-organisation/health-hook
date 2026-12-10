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
        self.saved = journal.JOURNAL, journal.LATEST, journal.SETTINGS
        journal.JOURNAL = str(Path(self.tmp.name) / "journal.jsonl")
        journal.LATEST = str(Path(self.tmp.name) / "latest.json")
        journal.SETTINGS = str(Path(self.tmp.name) / "settings.json")

    def tearDown(self):
        journal.JOURNAL, journal.LATEST, journal.SETTINGS = self.saved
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

    def summary(self, mode="evening"):
        return run(journal.summary, "2026-03-31", mode, NOW)

    def history(self, key, values, last=date(2026, 3, 30)):
        """values[0] on `last`, then the days before."""
        return [{"date": (last - timedelta(days=i)).isoformat(), key: v} for i, v in enumerate(values)]

    def test_summary_days_and_usual_range(self):
        run(journal.add, b64(self.history("steps", list(range(1000, 31000, 1000))) +
                             [{"date": "2026-03-31", "steps": 2500}]))
        s = self.summary()
        self.assertEqual(s["mode"], "evening")
        self.assertEqual(len(s["days"]), journal.DAYS_SHOWN)
        self.assertEqual(s["days"][-1], {"date": "2026-03-31", "steps": 2500, "today_partial": True})
        u = s["usual"]["steps"]
        self.assertEqual((u["days"], u["median"], u["avg7"]), (30, 15500, 4000))   # 1000..7000 the 7 days before
        self.assertEqual((u["low"], u["high"]), (3900, 27100))

    def test_summary_usual_range_needs_enough_days(self):
        run(journal.add, b64(self.history("resting_heart_rate", [70] * 19),
                             {"resting_heart_rate": [94, "2026-03-31T11:00:00Z"]}))
        s = self.summary()
        self.assertNotIn("resting_heart_rate", s["usual"])    # 19 days < 20: no comparison
        self.assertEqual(s["latest"]["resting_heart_rate"], {"value": 94, "measured": "1 h ago"})
        self.assertEqual(s["notable"], [])

    def test_summary_notable_and_runs(self):
        # usual 10000 steps; the last 3 complete days around 2000, the one before them a usual day
        run(journal.add, b64(self.history("steps", [2000, 2100, 2200, 12000] + [10000 + i for i in range(40)])))
        n = self.summary()["notable"]
        self.assertIn({"metric": "steps", "when": "yesterday (complete day)", "value": 2000, "unit": "steps",
                       "is": "below usual range"}, n)
        self.assertIn({"metric": "steps", "run": "3 days in a row below usual range"}, n)

    def test_summary_leaves_out_measurements_older_than_24_hours(self):
        run(journal.add, b64([{"date": "2026-03-30", "heart_rate_avg": 75}],
                             {"resting_heart_rate": [81, "2026-03-30T11:00:00Z"],
                              "spo2": [97, "2026-03-30T13:00:00Z"]}))
        self.assertEqual(self.summary()["latest"], {"spo2": {"value": 97, "measured": "23 h ago"}})

    def test_summary_goals(self):
        run(journal.add, b64(self.history("steps", [9000, 3000, 8500]) + [{"date": "2026-03-31", "steps": 5400}]))
        settings = {"goals": {"steps": 8000, "sleep": 7.5}, "summary": {"morning": "08:30"}}
        run(journal.add, base64.b64encode(json.dumps({"days": [], "settings": settings}).encode()).decode())
        g = self.summary()["goals"]
        self.assertEqual(g["steps"], {"goal": 8000, "unit": "steps", "yesterday": 9000, "today_so_far": 5400,
                                      "met_last_7": "2 of 3 measured days"})
        self.assertEqual(g["sleep"], {"goal": 7.5, "unit": "h", "met_last_7": "0 of 0 measured days"})

    def test_summary_fingerprint(self):
        run(journal.add, b64([{"date": "2026-03-31", "sleep": 7}]))
        s = self.summary()
        self.assertEqual(self.summary()["fingerprint"], s["fingerprint"])
        run(journal.add, b64([], {"hrv": [40, "2026-03-31T10:00:00Z"]}))
        self.assertNotEqual(self.summary()["fingerprint"], s["fingerprint"])

if __name__ == "__main__":
    unittest.main()
