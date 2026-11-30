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
  catches someone "tightening" the threshold to make a claim look real;
* the observed rows still **share one element count** -- the band is defined on
  seconds per 1000 elements, while ``is_noise`` takes raw seconds, so the two
  agree only while every row carries the same number of ``<testcase>`` elements.

What it cannot do: tell a faster run from a slower one. ``change_ratio`` is
direction-agnostic by design; the claim being guarded is "this change made CI
faster", and both of its directions are equally unsupported by one pair.
"""

from __future__ import annotations

import itertools
import unittest

from scripts import ci_timing


class ObservedNoiseTests(unittest.TestCase):
    """Four ``backend-tests`` pytest durations from the window that set the band."""

    #: (commit, seconds, elements) -- the two extremes of the ten-run window plus
    #: their neighbours. All four carry 7074 elements, which is what makes the raw
    #: ratio below equal the normalised one (40.43 -> 65.75 per 1000).
    OBSERVED = (
        ("df0d56b", 285.99, 7074),
        ("aa57a00", 289.86, 7074),
        ("e2718dd", 435.32, 7074),
        ("54dd43d", 465.12, 7074),
    )

    def test_every_observed_pair_is_noise(self):
        for (left, left_s, _), (right, right_s, _) in itertools.combinations(self.OBSERVED, 2):
            with self.subTest(pair=f"{left}->{right}"):
                self.assertTrue(
                    ci_timing.is_noise(left_s, right_s),
                    f"{left_s}s -> {right_s}s must not be read as signal",
                )

    def test_the_observed_rows_share_one_element_count(self):
        """Otherwise the raw ratio is not the normalised ratio the band describes."""
        counts = {elements for _, _, elements in self.OBSERVED}
        self.assertEqual(
            len(counts),
            1,
            f"rows mix element counts {sorted(counts)}; re-normalise before pinning",
        )

    def test_the_band_is_symmetric(self):
        """Directing the comparison must not change the verdict."""
        self.assertTrue(ci_timing.is_noise(285.99, 465.12))
        self.assertTrue(ci_timing.is_noise(465.12, 285.99))
        self.assertAlmostEqual(
            ci_timing.change_ratio(285.99, 465.12),
            ci_timing.change_ratio(465.12, 285.99),
        )

    def test_the_band_covers_what_was_measured(self):
        """The load-bearing one: a tightened threshold would hide real noise."""
        measured = ci_timing.summarise([seconds for _, seconds, _ in self.OBSERVED])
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
        stats = ci_timing.summarise([285.99, 289.86, 435.32, 465.12])
        self.assertEqual(stats["n"], 4)
        self.assertAlmostEqual(stats["min"], 285.99)
        self.assertAlmostEqual(stats["max"], 465.12)
        self.assertAlmostEqual(stats["median"], 362.59)
        self.assertAlmostEqual(stats["spread"], 465.12 / 285.99, places=6)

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
        """The widest pair actually seen must still come back as noise."""
        self.assertEqual(ci_timing.main(["285.99", "465.12"]), 0)

    def test_missing_or_bad_arguments_are_refused(self):
        self.assertEqual(ci_timing.main([]), 2)
        self.assertEqual(ci_timing.main(["294.36", "soon"]), 2)


if __name__ == "__main__":
    unittest.main()
