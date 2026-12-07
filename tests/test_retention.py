from datetime import date
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from retention_audit import audit

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "quarter-close.json"
REVIEW = date(2026, 9, 30)


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(DEMO.read_text(encoding="utf-8"))

    def results(self, when=REVIEW):
        return {a["id"]: a for a in audit(self.fixture, when)["objects"]}

    def test_realistic_demo_all_statuses(self):
        expected = {"closed":"eligible_for_review", "retained":"retain", "hold":"held",
                    "uncovered":"uncovered", "future":"future", "exact":"eligible_for_review"}
        self.assertEqual({k: a["status"] for k, a in self.results().items()}, expected)

    def test_overlapping_rules_use_latest_date(self):
        bill = self.results()["retained"]
        self.assertEqual(bill["policy_review_date"], "2027-07-01")
        self.assertEqual([r["id"] for r in bill["matched_rules"]], ["archive-baseline", "billing-extended"])

    def test_hold_release_exclusive(self):
        self.assertEqual(self.results(date(2026, 9, 29))["closed"]["status"], "held")
        self.assertEqual(self.results()["closed"]["active_holds"], [])

    def test_hold_protects_uncovered_item(self):
        self.fixture["holds"].append({"id": "protect-uncovered", "bucket": "scratch",
                                       "key": "imports/*", "start": "2026-09-30"})
        self.assertEqual(self.results()["uncovered"]["status"], "held")
        self.assertIsNone(self.results()["uncovered"]["policy_review_date"])

    def test_exact_review_day(self):
        self.assertEqual(self.results(date(2026, 9, 29))["exact"]["status"], "retain")
        self.assertEqual(self.results()["exact"]["status"], "eligible_for_review")

    def test_reordering_has_no_effect(self):
        before = audit(self.fixture, REVIEW)
        for values in self.fixture.values():
            values.reverse()
        self.assertEqual(audit(self.fixture, REVIEW), before)

    def test_duplicate_inventory_id_is_invalid(self):
        self.fixture["objects"].append(self.fixture["objects"][0])
        with self.assertRaisesRegex(ValueError, "duplicate id closed"):
            audit(self.fixture, REVIEW)

    def test_bad_inactive_hold_scope_is_still_invalid(self):
        self.fixture["holds"].append({"id":"invalid","bucket":"","key":"*","start":"2027-01-01"})
        with self.assertRaisesRegex(ValueError, "bucket"):
            audit(self.fixture, REVIEW)

    def cli(self, *flags, path=DEMO):
        return subprocess.run([sys.executable, str(ROOT / "retention_audit.py"), str(path), *flags],
                              capture_output=True, text=True, check=False)

    def test_cli_normal_and_gate(self):
        normal = self.cli("--as-of", "2026-09-30")
        strict = self.cli("--as-of", "2026-09-30", "--fail-uncovered")
        self.assertEqual((normal.returncode, strict.returncode), (0, 1))
        self.assertEqual(normal.stdout, strict.stdout)
        self.assertEqual(json.loads(strict.stdout)["counts"]["eligible_for_review"], 2)

    def test_cli_invalid_date(self):
        bad = self.cli("--as-of", "2026-02-29")
        self.assertEqual(bad.returncode, 2)
        self.assertEqual(bad.stdout, "")
        self.assertIn("invalid calendar date", bad.stderr)

    def test_cli_duplicate_json_property(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "duplicate.json"
            p.write_text('{"rules":[],"rules":[],"holds":[],"objects":[]}', encoding="utf-8")
            bad = self.cli("--as-of", "2026-09-30", path=p)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("duplicate JSON property rules", bad.stderr)
