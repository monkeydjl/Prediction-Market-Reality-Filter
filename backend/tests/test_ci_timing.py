"""The CI duration rule: is that difference signal, or runner noise? (53.190)

Why this is a test and not a sentence in a report: §6 of
``docs/ops/CI_RUN_2026-11-29.md`` recorded "backend 8m22s -> 5m53s, cause
unverified". One run later the same job went back to 8m32s on a commit that
changed a workflow comment. A number that moves 50 % under an inert diff is not
a measurement of anything a single run can settle -- so the boundary lives in
``scripts/ci_timing.py`` and this file pins it.

Three things are asserted, and they fail for different reasons:

* the durations actually observed are classified **noise** -- if the band drops
  below what was measured, this reddens;
* an absurd change is classified **signal** -- a ``return True`` stub reddens
  here, so the first assertion cannot pass vacuously;
* the band constant still **covers the measurements** -- this is the one that
  catches someone "tightening" the threshold to make a claim look real.

What it cannot do: tell a faster run from a slower one. ``change_ratio`` is
direction-agnostic by design; the claim being guarded is "this change made CI
faster", and both of its directions are equally unsupported by one pair.
"""

from __future__ import annotations

import unittest

from scripts import ci_timing


class ObservedNoiseTests(unittest.TestCase):
    """The three ``backend-tests`` pytest durations that motivated this module."""

    #: (commit, seconds) -- ecd294e 7029 tests, 52bf44f and 0afce5b 7036 each.
    OBSERVED = (
        ("ecd294e", 430.78),
        ("52bf44f", 294.36),
        ("0afce5b", 442.46),
    )

    def test_every_observed_pair_is_noise(self):
        for (left, left_s), (right, right_s) in [
            (self.OBSERVED[0], self.OBSERVED[1]),
            (self.OBSERVED[1], self.OBSERVED[2]),
            (self.OBSERVED[0], self.OBSERVED[2]),
        ]:
            with self.subTest(pair=f"{left}->{right}"):
                self.assertTrue(
                    ci_timing.is_noise(left_s, right_s),
                    f"{left_s}s -> {right_s}s must not be read as signal",
                )

    def test_the_band_is_symmetric(self):
        """Directing the comparison must not change the verdict."""
        self.assertTrue(ci_timing.is_noise(294.36, 442.46))
        self.assertTrue(ci_timing.is_noise(442.46, 294.36))
        self.assertAlmostEqual(
            ci_timing.change_ratio(294.36, 442.46),
            ci_timing.change_ratio(442.46, 294.36),
        )

    def test_the_band_covers_what_was_measured(self):
        """The load-bearing one: a tightened threshold would hide real noise."""
        measured = ci_timing.summarise([seconds for _, seconds in self.OBSERVED])
        self.assertGreaterEqual(
            ci_timing.NOISE_RATIO,
            measured["spread"],
            f"band {ci_timing.NOISE_RATIO}x is below the measured spread "
            f"{measured['spread']:.2f}x",
        )

    def test_a_real_change_is_not_called_noise(self):
        """Positive control: without this, ``return True`` would pass above."""
        self.assertFalse(ci_timing.is_noise(300.0, 1200.0))
        self.assertFalse(ci_timing.is_noise(300.0, 90.0))


class SummariseTests(unittest.TestCase):
    def test_reports_the_spread_of_the_observed_runs(self):
        stats = ci_timing.summarise([430.78, 294.36, 442.46])
        self.assertEqual(stats["n"], 3)
        self.assertAlmostEqual(stats["min"], 294.36)
        self.assertAlmostEqual(stats["max"], 442.46)
        self.assertAlmostEqual(stats["median"], 430.78)
        self.assertAlmostEqual(stats["spread"], 442.46 / 294.36, places=6)

    def test_one_sample_is_a_spread_of_one(self):
        stats = ci_timing.summarise([300.0])
        self.assertEqual(stats["spread"], 1.0)

    def test_empty_and_non_positive_are_refused(self):
        with self.assertRaises(ValueError):
            ci_timing.summarise([])
        for bad in (0, -1.0):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                ci_timing.summarise([bad])

    def test_a_band_at_or_below_one_is_refused(self):
        """A band of 1.0 would classify every change as signal."""
        for bad in (1.0, 0.9):
            with self.subTest(band=bad), self.assertRaises(ValueError):
                ci_timing.is_noise(300.0, 301.0, band=bad)


class CommandLineTests(unittest.TestCase):
    """The CLI is how this gets run by hand next to a fresh CI run."""

    def test_observed_runs_print_a_noise_verdict(self):
        self.assertEqual(ci_timing.main(["294.36", "442.46"]), 0)

    def test_missing_or_bad_arguments_are_refused(self):
        self.assertEqual(ci_timing.main([]), 2)
        self.assertEqual(ci_timing.main(["294.36", "soon"]), 2)


if __name__ == "__main__":
    unittest.main()
