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


class NonFiniteInputs(unittest.TestCase):
    """nan and inf are usage errors, not $inf bills or a nan% cache share."""

    def test_every_numeric_flag_refuses_nan_and_inf(self):
        flags = ("--in-tokens", "--out-tokens", "--in-rate", "--out-rate",
                 "--per-request", "--req-day")
        for flag in flags:
            for value in ("nan", "inf"):
                with self.subTest(flag=flag, value=value):
                    code, out, err = run(flag, value)
                    self.assertEqual(code, 2, out)
                    self.assertIn("must be a finite number", err)
                    self.assertEqual(out, "")

    def test_a_nan_cache_share_is_a_usage_error(self):
        code, out, err = run("--cache-share", "nan")
        self.assertEqual(code, 2, out)
        self.assertIn("must be a finite number", err)
        self.assertEqual(out, "")

    def test_a_nan_compare_share_is_a_usage_error_with_json(self):
        code, out, err = run("--compare", "nan", "0.5", "--json")
        self.assertEqual(code, 2, out)
        self.assertIn("must be a finite number", err)
        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
