"""Tests of homeassistant/health_hook/journal.py. Run: python3 -m unittest discover -s tools -p "test_*.py" """
import base64
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from datetime import date, timedelta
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


def b64(days):
    return base64.b64encode(json.dumps({"days": days}).encode()).decode()


class JournalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        journal.JOURNAL = str(Path(self.tmp.name) / "journal.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def lines(self):
        return [json.loads(line) for line in Path(journal.JOURNAL).read_text().splitlines()]

    def test_add_merges_by_date_latest_wins(self):
        run(journal.add, b64([{"date": "2026-01-02", "steps": 100, "sleep": 7.5}]))
        r = run(journal.add, b64([{"date": "2026-01-02", "steps": 900}, {"date": "2026-01-01", "hrv": 40}]))
        self.assertEqual(r, {"merged_days": 2, "journal_days": 2})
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

    def test_summary_new_values_against_baseline(self):
        today = date(2026, 3, 31)
        days = [{"date": (today - timedelta(days=i)).isoformat(), "steps": 1000 * i, "hrv": 40 + i} for i in range(0, 10)]
        run(journal.add, b64(days))
        s = run(journal.summary, today.isoformat(), "2026-03-29")
        self.assertEqual(s["new_since"], "2026-03-29")
        steps = s["metrics"]["steps"]
        self.assertEqual(steps["unit"], "steps")
        self.assertEqual((steps["new_avg"], steps["new_days"]), (1500, 2))   # 29 and 30: today's total is partial
        self.assertEqual((steps["baseline_avg30"], steps["baseline_days30"]), (6000, 7))   # 22..28: before the new days
        self.assertEqual((s["metrics"]["hrv"]["new_avg"], s["metrics"]["hrv"]["new_days"]), (41, 3))   # today counts

    def test_summary_leaves_out_metrics_without_new_values(self):
        # an old resting heart rate must not look like the current trend
        run(journal.add, b64([{"date": "2026-03-20", "resting_heart_rate": 81},
                              {"date": "2026-03-10", "resting_heart_rate": 69},
                              {"date": "2026-03-30", "heart_rate_avg": 75}]))
        s = run(journal.summary, "2026-03-31", "2026-03-30T08:00:00")
        self.assertEqual(list(s["metrics"]), ["heart_rate_avg"])
        self.assertNotIn("baseline_avg30", s["metrics"]["heart_rate_avg"])

    def test_summary_window_and_fingerprint(self):
        run(journal.add, b64([{"date": f"2026-03-{d:02d}", "sleep": 7} for d in range(1, 32)]))
        s = run(journal.summary, "2026-03-31", "-")
        self.assertEqual((s["new_since"], s["metrics"]["sleep"]["new_days"]), ("2026-03-25", 7))   # 7 days at most
        self.assertEqual(run(journal.summary, "2026-03-31", "-")["fingerprint"], s["fingerprint"])
        run(journal.add, b64([{"date": "2026-03-31", "sleep": 8}]))
        self.assertNotEqual(run(journal.summary, "2026-03-31", "-")["fingerprint"], s["fingerprint"])


if __name__ == "__main__":
    unittest.main()
