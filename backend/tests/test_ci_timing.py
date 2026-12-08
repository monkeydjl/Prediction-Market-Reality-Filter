"""The CI duration rule: is that difference signal, or runner noise? (53.190)

Why this is a test and not a sentence in a report: §6 of
``docs/ops/CI_RUN_2026-11-29.md`` recorded "backend 8m22s -> 5m53s, cause
unverified". One run later the same job went back to 8m32s on a commit that
changed a workflow comment. A number that moves 50 % under an inert diff is not
a measurement of anything a single run can settle -- so the boundary lives in
``scripts/ci_timing.py`` and this file pins it.

Four things are asserted, and they fail for different reasons:

* the runs actually observed are classified **noise** -- if the band drops below
  what was measured, this reddens;
* an absurd change is classified **signal** -- a ``return True`` stub reddens
  here, so the first assertion cannot pass vacuously;
* the band constant still **covers the measurements** -- this is the one that
  catches someone "tightening" the threshold to make a claim look real;
* the metric **divides by both factors**. Dropping ``witness`` is caught by the
  verdicts themselves, because the rows span 10-21 s of machine; dropping
  ``elements`` is not -- the pinned rows span 7074..7075 elements, one apart --
  so that half is pinned by an explicit construction (double the suite, double
  its duration) instead of being inferred from a verdict.

A fifth assertion is the empirical argument for the metric in one line: on the
widest pair actually observed, **raw seconds exceed the band and the normalised
metric does not** -- same suite, two machines.

What it cannot do: tell a faster run from a slower one. ``change_ratio`` is
direction-agnostic by design; the claim being guarded is "this change made CI
faster", and both of its directions are equally unsupported by one pair.
"""

from __future__ import annotations

import itertools
import math
import unittest

from scripts import ci_timing


class ObservedNoiseTests(unittest.TestCase):
    """Five ``backend-tests`` runs from the fifteen-run window that set the band."""

    #: (commit, seconds, elements, witness) -- ``54dd43d`` and ``8d0bd5f`` are the
    #: two extremes of the normalised metric (3.1310 and 3.8642); the other three
    #: sit between them at three more witness values, so the pairs below exercise
    #: the division instead of comparing rows that share a machine.
    OBSERVED = (
        ("df0d56b", 285.99, 7074, 12.0),
        ("e2718dd", 435.32, 7074, 18.0),
        ("54dd43d", 465.12, 7074, 21.0),
        ("52ce73c", 367.85, 7075, 14.0),
        ("8d0bd5f", 273.39, 7075, 10.0),
    )

    def samples(self) -> list[ci_timing.Sample]:
        return [
            ci_timing.Sample(seconds, elements, witness)
            for _, seconds, elements, witness in self.OBSERVED
        ]

    def test_every_observed_pair_is_noise(self):
        for baseline, current in itertools.combinations(self.samples(), 2):
            with self.subTest(pair=f"{baseline.seconds}->{current.seconds}"):
                self.assertTrue(
                    ci_timing.is_noise(baseline, current),
                    f"{baseline.seconds}s@{baseline.witness:.0f} -> "
                    f"{current.seconds}s@{current.witness:.0f} must not be read as signal",
                )

    def test_the_band_is_symmetric(self):
        """Directing the comparison must not change the verdict."""
        slow = ci_timing.Sample(465.12, 7074, 21.0)
        fast = ci_timing.Sample(273.39, 7075, 10.0)
        self.assertTrue(ci_timing.is_noise(slow, fast))
        self.assertTrue(ci_timing.is_noise(fast, slow))
        self.assertAlmostEqual(
            ci_timing.change_ratio(slow.seconds, fast.seconds),
            ci_timing.change_ratio(fast.seconds, slow.seconds),
        )

    def test_the_band_covers_what_was_measured(self):
        """The load-bearing one: a tightened threshold would hide real noise."""
        measured = ci_timing.summarise(self.samples())
        self.assertGreaterEqual(
            ci_timing.NOISE_RATIO,
            measured["spread"],
            f"band {ci_timing.NOISE_RATIO}x is below the measured spread "
            f"{measured['spread']:.4f}x",
        )

    def test_raw_seconds_exceed_the_band_where_the_metric_does_not(self):
        """The widest pair seen: the argument for the witness in two numbers.

        These two runs are the same suite on two different machines, so a hit
        here is a false signal -- the one the old raw-seconds band had to be
        widened to 1.75 to avoid.
        """
        slow = ci_timing.Sample(465.12, 7074, 21.0)
        fast = ci_timing.Sample(273.39, 7075, 10.0)
        raw = ci_timing.change_ratio(slow.seconds, fast.seconds)
        normalised = ci_timing.change_ratio(
            ci_timing.normalise(slow), ci_timing.normalise(fast)
        )
        self.assertGreater(raw, ci_timing.NOISE_RATIO)
        self.assertLess(normalised, ci_timing.NOISE_RATIO)

    def test_a_real_change_is_not_called_noise(self):
        """Positive control: without this, ``return True`` would pass above."""
        machine = 12.0
        baseline = ci_timing.Sample(300.0, 7000, machine)
        self.assertFalse(ci_timing.is_noise(baseline, ci_timing.Sample(1200.0, 7000, machine)))
        self.assertFalse(ci_timing.is_noise(baseline, ci_timing.Sample(90.0, 7000, machine)))

    def test_the_metric_divides_by_both_factors(self):
        """Neither factor may be dropped without a red test.

        With ``elements`` dropped, "we doubled the suite" becomes "CI got
        slower"; with ``witness`` dropped, "we drew a faster runner" does.
        """
        base = ci_timing.Sample(300.0, 7000, 12.0)
        doubled = ci_timing.Sample(600.0, 14000, 12.0)
        slower_machine = ci_timing.Sample(300.0, 7000, 18.0)

        self.assertAlmostEqual(ci_timing.normalise(doubled), ci_timing.normalise(base))
        self.assertTrue(ci_timing.is_noise(base, doubled))
        self.assertLess(ci_timing.normalise(slower_machine), ci_timing.normalise(base))
        # Same duration on a machine twice as fast reads as a regression -- correct,
        # because the suite did not speed up when the hardware did.
        self.assertFalse(ci_timing.is_noise(base, ci_timing.Sample(300.0, 7000, 6.0)))


class SummariseTests(unittest.TestCase):
    def test_reports_the_spread_of_the_observed_runs(self):
        observations = [
            ci_timing.Sample(285.99, 7074, 12.0),
            ci_timing.Sample(435.32, 7074, 18.0),
            ci_timing.Sample(465.12, 7074, 21.0),
            ci_timing.Sample(367.85, 7075, 14.0),
            ci_timing.Sample(273.39, 7075, 10.0),
        ]
        stats = ci_timing.summarise(observations)
        self.assertEqual(stats["n"], 5)
        self.assertAlmostEqual(stats["min"], 3.1310, places=4)
        self.assertAlmostEqual(stats["max"], 3.8642, places=4)
        self.assertAlmostEqual(stats["median"], 3.4188, places=4)
        self.assertAlmostEqual(stats["spread"], 1.2342, places=4)
        self.assertEqual(stats["witness_min"], 10.0)
        self.assertEqual(stats["witness_max"], 21.0)

    def test_one_sample_is_a_spread_of_one(self):
        stats = ci_timing.summarise([ci_timing.Sample(300.0, 7000, 12.0)])
        self.assertEqual(stats["spread"], 1.0)

    def test_empty_and_non_positive_are_refused(self):
        with self.assertRaises(ValueError):
            ci_timing.summarise([])
        for bad in (0, -1.0):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                ci_timing.summarise([ci_timing.Sample(bad, 7000, 12.0)])
        for bad_elements in (0, -7000):
            with self.subTest(elements=bad_elements), self.assertRaises(ValueError):
                ci_timing.Sample(300.0, bad_elements, 12.0)

    def test_a_duration_without_its_context_is_refused(self):
        """The old signature took bare seconds; that call must no longer type-check."""
        with self.assertRaises(TypeError):
            ci_timing.summarise([300.0])
        with self.assertRaises(TypeError):
            ci_timing.Sample(300.0, True, 12.0)

    def test_a_band_at_or_below_one_is_refused(self):
        """A band of 1.0 would classify every change as signal."""
        baseline = ci_timing.Sample(300.0, 7000, 12.0)
        current = ci_timing.Sample(301.0, 7000, 12.0)
        for bad in (1.0, 0.9):
            with self.subTest(band=bad), self.assertRaises(ValueError):
                ci_timing.is_noise(baseline, current, band=bad)


class ClosedWindowTests(unittest.TestCase):
    """The third window (closed 2026-12-08 at ``f620ea5``) must stay inside the band.

    ``ObservedNoiseTests.OBSERVED`` deliberately keeps the fifteen runs that *set*
    the constant -- it is provenance, not the latest population. This class pins the
    latest population instead: the two ends of the forty-two-run window, whose range
    is what the band has to cover.
    """

    #: ``d159daa`` (439.58 s at a 21 s witness) and ``3cc6739`` (266.02 s at 10 s),
    #: both 7077 elements -- the window's min and max on the normalised metric.
    EXTREMES = (
        ("d159daa", 439.58, 7077, 21.0),
        ("3cc6739", 266.02, 7077, 10.0),
    )

    def extremes(self) -> list[ci_timing.Sample]:
        return [
            ci_timing.Sample(seconds, elements, witness)
            for _, seconds, elements, witness in self.EXTREMES
        ]

    def test_the_band_covers_the_closed_window(self):
        stats = ci_timing.summarise(self.extremes())
        self.assertAlmostEqual(stats["min"], 2.9578, places=4)
        self.assertAlmostEqual(stats["max"], 3.7589, places=4)
        self.assertAlmostEqual(stats["spread"], 1.270854, places=5)
        self.assertGreaterEqual(ci_timing.NOISE_RATIO, stats["spread"])
        self.assertTrue(ci_timing.is_noise(self.extremes()[0], self.extremes()[1]))

    def test_the_formula_would_ask_for_more_so_this_is_a_lower_bound(self):
        """The whole range asks 1.35; 1.30 is the rule's answer, not the formula's."""
        full = ci_timing.summarise(self.extremes())
        skipped = ci_timing.summarise(
            [ci_timing.Sample(444.30, 7077, 20.0), ci_timing.Sample(266.02, 7077, 10.0)]
        )
        formula = math.ceil(full["spread"] * 1.05 / 0.05) * 0.05
        self.assertAlmostEqual(formula, 1.35, places=6)
        self.assertAlmostEqual(skipped["spread"], 1.197479, places=5)
        self.assertLess(formula, 1.36)
        self.assertGreater(formula, ci_timing.NOISE_RATIO)


class CommandLineTests(unittest.TestCase):
    """The CLI is how this gets run by hand next to a fresh CI run."""

    def test_observed_runs_print_a_noise_verdict(self):
        """The widest pair actually seen must still come back as noise."""
        self.assertEqual(ci_timing.main(["285.99", "7074", "12", "465.12", "7074", "21"]), 0)

    def test_missing_or_bad_arguments_are_refused(self):
        self.assertEqual(ci_timing.main([]), 2)
        self.assertEqual(ci_timing.main(["294.36", "7053"]), 2)
        self.assertEqual(ci_timing.main(["294.36", "7053", "12", "285.99"]), 2)
        self.assertEqual(ci_timing.main(["294.36", "7053", "soon"]), 2)
        self.assertEqual(ci_timing.main(["294.36", "0", "12"]), 2)


if __name__ == "__main__":
    unittest.main()
