"""Tests of tools/generate_ha_package.py --person (one more person on the same Home Assistant).
Run: python3 -m unittest discover -s tools -p "test_*.py" """
import importlib.util
import re
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("gen", Path(__file__).resolve().parent / "generate_ha_package.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)


class PersonTest(unittest.TestCase):
    def setUp(self):
        self.main = gen.personalize(gen.render(), "alex", "Alex")
        self.summary = gen.personalize(gen.SUMMARY.read_text(encoding="utf-8"), "alex", "Alex")

    def test_every_identifier_is_prefixed(self):
        # nothing may stay shared with the first person (sensors, events, secret, scripts, shell commands)
        for text in (self.main, self.summary):
            ids = set(re.findall(r"\bhealth_hook_\w+", text))
            self.assertTrue(ids)
            # health_hook_alex alone: the file names (health_hook_alex.yaml)
            self.assertEqual({i for i in ids if not i.startswith("health_hook_alex_") and i != "health_hook_alex"}, set())

    def test_names_journal_and_secret(self):
        self.assertIn("webhook_id: !secret health_hook_alex_webhook_id", self.main)
        self.assertIn("      - name: Health Hook Alex Steps\n        unique_id: health_hook_alex_steps", self.main)
        self.assertIn("alias: Health Hook Alex — receive", self.main)
        self.assertIn("event_type: health_hook_alex_received", self.main)
        self.assertIn("journal.py --person alex add {{ b64 }}", self.main)
        self.assertIn("journal.py --person alex summary {{ today }}", self.main)
        self.assertIn("/config/health_hook/journal_alex.jsonl", self.main)
        # the summary reads Alex's journal, sensor and events
        self.assertIn("shell_command.health_hook_alex_journal_summary", self.summary)
        self.assertIn("state_attr('sensor.health_hook_alex_summary', 'fingerprint')", self.summary)
        self.assertIn("state_attr('sensor.health_hook_alex_settings', 'summary')", self.summary)
        self.assertIn("event_type: health_hook_alex_manual_sync", self.summary)
        self.assertIn("- name: Health Hook Alex summary", self.summary)
        # entity ids follow the names: sensor.health_hook_alex_app_expiration ← "Health Hook Alex app expiration"
        self.assertIn("entity_id: sensor.health_hook_alex_app_expiration", self.main)
        self.assertIn("- name: Health Hook Alex app expiration", self.main)

    def test_default_package_unchanged(self):
        self.assertNotIn("--person", gen.render())

    def test_name_must_match_the_id(self):
        self.assertEqual(gen.slugify("Zoé Martin"), "zoe_martin")
        with self.assertRaises(SystemExit):
            gen.write_person("alex", "Alexandre")


if __name__ == "__main__":
    unittest.main()
