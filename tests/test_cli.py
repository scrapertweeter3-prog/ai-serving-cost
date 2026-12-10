"""Tests for the Python CLI and the math it mirrors.

Run from the repository root:

    python3 -m unittest discover -s tests

No network, no install: every case runs `aiservingcost.py` in a subprocess, the
way a user does, or imports the module to pin the clamping contract the README
describes.
"""

import json
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "aiservingcost.py"
sys.path.insert(0, str(ROOT))

import aiservingcost  # noqa: E402


def run(*args):
    """Run the CLI with args and return (exit code, stdout, stderr)."""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


class ReadmeExample(unittest.TestCase):
    def test_default_run_matches_the_readme_worked_example(self):
        code, out, err = run("--in-tokens", "10000", "--out-tokens", "500",
                             "--in-rate", "3", "--out-rate", "15",
                             "--cache-share", "0.3", "--req-day", "20000")
        self.assertEqual(code, 0, err)
        # The values, not the column padding: the tool pads to its widest label.
        self.assertRegex(out, r"Cost/request\s+\$0\.029000")
        self.assertRegex(out, r"Monthly bill\s+\$17,400\.00")
        self.assertRegex(out, r"Monthly input-cache savings\s+\$5,400\.00")

    def test_json_output_parses_for_a_single_request(self):
        code, out, err = run("--json")
        self.assertEqual(code, 0, err)
        parsed = json.loads(out)
        self.assertEqual(parsed["Cost/request"], "$0.029000")
        self.assertEqual(parsed["Cached share"], "30%")


class CompareMode(unittest.TestCase):
    def test_a_decisive_compare_prints_both_costs_and_exits_zero(self):
        code, out, err = run("--compare", "0.3", "0.6")
        self.assertEqual(code, 0, err)
        self.assertIn("cache share 30% -> $0.029000/request", out)
        self.assertIn("cache share 60% -> $0.020000/request", out)
        self.assertIn("60% wins, saves $0.009000/request", out)

    def test_a_tie_exits_one_and_says_so(self):
        code, out, err = run("--compare", "0.3", "0.3")
        self.assertEqual(code, 1, err)
        self.assertIn("tie: the two cache shares cost the same", out)

    def test_a_share_above_one_is_a_usage_error(self):
        code, out, err = run("--compare", "0.3", "2")
        self.assertEqual(code, 2)
        self.assertIn("must be a share of input traffic from 0 to 1", err)


class CacheShare(unittest.TestCase):
    def test_a_share_above_one_is_a_usage_error(self):
        code, out, err = run("--cache-share", "2")
        self.assertEqual(code, 2)
        self.assertIn("must be a share of input traffic from 0 to 1", err)
        self.assertEqual(out, "")

    def test_a_negative_share_is_a_usage_error(self):
        code, out, err = run("--cache-share", "-0.1")
        self.assertEqual(code, 2)
        self.assertIn("must be >= 0", err)


class ClampContract(unittest.TestCase):
    """The README's method section: a bad telemetry share cannot move a cost."""

    def test_request_cost_ignores_a_share_above_one(self):
        full = aiservingcost.request_cost(10_000, 500, 3, 15, 0.0, 0.0005)
        clamped = aiservingcost.request_cost(10_000, 500, 3, 15, 2.0, 0.0005)
        self.assertAlmostEqual(clamped, full - 0.03)

    def test_cache_savings_ignores_a_negative_share(self):
        self.assertEqual(aiservingcost.cache_savings(10_000, 3, -1.0), 0.0)

    def test_cache_savings_caps_a_share_above_one(self):
        self.assertAlmostEqual(
            aiservingcost.cache_savings(10_000, 3, 2.0),
            aiservingcost.token_cost(10_000, 3),
        )


class MonthDays(unittest.TestCase):
    """--month-days sets the month length for the bill and the cache savings."""

    def test_default_is_a_30_day_month(self):
        default = run()
        explicit = run("--month-days", "30")
        self.assertEqual(default, explicit)
        self.assertRegex(default[1], r"Monthly bill\s+\$17,400\.00")

    def test_a_31_day_month_scales_the_bill_and_the_savings(self):
        code, out, err = run("--month-days", "31")
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"Monthly bill\s+\$17,980\.00")
        self.assertRegex(out, r"Monthly input-cache savings\s+\$5,580\.00")

    def test_json_output_uses_the_month_length(self):
        code, out, err = run("--month-days", "28", "--json")
        self.assertEqual(code, 0, err)
        parsed = json.loads(out)
        self.assertEqual(parsed["Monthly bill"], "$16,240.00")
        self.assertEqual(parsed["Monthly input-cache savings"], "$5,040.00")

    def test_zero_negative_and_nan_days_are_usage_errors(self):
        for bad in ("0", "-1", "nan"):
            with self.subTest(days=bad):
                code, out, err = run("--month-days", bad)
                self.assertEqual(code, 2)
                self.assertIn("argument --month-days: ", err)
                self.assertEqual(out, "")

    def test_monthly_bill_takes_the_month_length(self):
        self.assertAlmostEqual(aiservingcost.monthly_bill(0.029, 20_000),
                               17_400.0)
        self.assertAlmostEqual(
            aiservingcost.monthly_bill(0.029, 20_000, month_days=31), 17_980.0)


class NegativeInputs(unittest.TestCase):
    """Library functions must reject negative inputs instead of billing negative money."""

    def test_token_cost_rejects_negative_tokens(self):
        with self.assertRaises(ValueError):
            aiservingcost.token_cost(-50_000, 3)

    def test_token_cost_rejects_negative_rate(self):
        with self.assertRaises(ValueError):
            aiservingcost.token_cost(50_000, -3)

    def test_request_cost_rejects_negative_input_tokens(self):
        with self.assertRaises(ValueError):
            aiservingcost.request_cost(-10_000, 500, 3, 15, 0.3, 0.0005)

    def test_request_cost_rejects_negative_per_request_fee(self):
        with self.assertRaises(ValueError):
            aiservingcost.request_cost(10_000, 500, 3, 15, 0.3, -0.0005)

    def test_positive_inputs_still_work(self):
        self.assertAlmostEqual(aiservingcost.token_cost(50_000, 3), 0.15)


if __name__ == "__main__":
    unittest.main()
