"""Is a CI job's duration change signal, or just runner noise? (53.190)

The same ``backend-tests`` pytest step, on near-identical commits:

===========  =========  ==========================================
commit       pytest     note
===========  =========  ==========================================
``ecd294e``  430.78 s   7029 tests (previous batch)
``52bf44f``  294.36 s   7036 tests
``0afce5b``  442.46 s   7036 tests -- **same set as above, 50 % slower**
===========  =========  ==========================================

The last two rows are the point: the second commit changed two service files and
two test files, the third changed a workflow comment and two documents, and the
test set is identical (7053 elements both times) -- yet the wall clock moved by
50 %. So a single run's duration is not evidence of an improvement, and not
evidence of a regression either.

Ten green ``main`` runs later the picture is wider, not narrower. The first
window -- the one the band was originally fitted on (2026-11-28 -> 11-30, closed
at ``e2718dd``; extremes and their neighbours, full ten rows in
``docs/ops/CI_TIMING.md`` appendix A):

===========  =========  ======  =========  ==========  ============
run          commit     passed  elements   pytest      s / 1000
===========  =========  ======  =========  ==========  ============
46450920286  ``df0d56b``  7057        7074   285.99 s         40.43
46449258701  ``aa57a00``  7057        7074   289.86 s         40.98
46455580443  ``e2718dd``  7057        7074   435.32 s         61.54
46453354820  ``54dd43d``  7057        7074   465.12 s         65.75
===========  =========  ======  =========  ==========  ============

Both columns are given on purpose: the normalised spread (40.43 -> 65.75) is
the one the band is defined on, and it equals the raw ratio here only because
all four rows carry the same 7074 elements. Mixing the two columns is how the
first version of this table overstated nothing and misled everyone anyway.

Why "machine difference" and not "clusters": the step timings the API exposes
settle it. Across fifteen runs the pytest step correlates +0.971 with the mypy
step (pure CPU, 10-21 s) and +0.941 with "Install backend dependencies" (pure
network, blind to the code under test; that figure is over the thirteen runs
whose steps were probed), and *within* a fixed mypy value the pytest time moves
by 3-6 % -- against 70 % across all fifteen. So the clumps in the distribution
mirror the quantised machine speed, not a hardware generation. The runner name
is a fresh "GitHub Actions 1000003xxx" every run and the only label is
"ubuntu-latest", so the machine cannot be identified after the fact; it can only
be pinned up front (a larger or self-hosted runner is a different population, and
would need a new window).

``docs/ops/CI_TIMING.md`` section 7 is where this went next: divide the pytest
step by an in-run witness and the fifteen-run spread falls from 1.70 on raw
seconds to 1.23 on the ratio, which is what the band below is now measured on.
Section 7.1 records the detail that decided the exact number -- the pytest step
has two readings (its own summary line, and the enclosing step's box) that differ
by 5-9 s over the thirteen runs whose boxes were probed -- 4.76 s on
``348c1d4``, sampled since -- and on the one this band is fed from the
element-normalised spread over the fourteen rows is 1.192806, which rounds to
1.30 and not 1.25.

A second, disjoint window re-measured it -- section 7.4: eight runs, 2026-12-01
to 12-03, closed at ``8a6445a``. Its spread is 1.193990 and it lands on 1.30
again -- not the formula returning the current value: 1.25 fails on it by
0.0037. Independent data reaching the same constant is what makes this
calibrated rather than fitted.

A third window closed the question for now -- section 7.6: forty-two runs,
2026-12-03 to 12-08, closed at ``f620ea5``. Its spread is 1.270854 and the
formula would ask for 1.35, but the minimum (2.9578) is a single reading: the
next-lowest is 3.1390, 6.13 % away, past the 5 % rule that settles an end.
Skipping that end gives 3.7589 / 3.1390 == 1.197479 -- 1.30 again, so the
constant holds at the price of being a *lower bound*: a second reading within
5 % of 2.9578 (<= 3.1057) would move it to 1.35. Forty-two samples produced
none and the measured rate is 1 in 42, which is why the window was closed on
the stopping rule rather than on a confirmation.

One caveat travels with it: the within-witness
floor is not global -- 3.69 % at 19 s, 4.98 % at 11 s, 10.35 % at 14 s, 4.70 % at
12 s, 9.61 % at 10 s, 14.58 % at 15 s, 1.48 % at 20 s, 2.39 % at 18 s, 13.57 %
at 13 s -- so a same-machine comparison can only claim a change above its own
class's floor.
No entry is a two-point one now, which is what makes their thin-reading history
worth keeping: readings were overturned three times here (0.13 % to 14.43 %,
2.03 % to 4.98 %, and 13 s from a lone 3.2030 to a pair 13.57 % apart the moment a
fresh run landed in the same bucket). The third-point cases then went both ways --
20 s's landed inside (1.48 % did not move), 18 s's landed outside (2.07 % to
2.39 %), 13 s's third landed inside (13.57 % stands, still R 1.70). A thin reading
is provisional *usually*, not always; either way it earns a row and not a floor.
That floor is a threshold only where it is well under the rounding bound its
denominator allows: measured/allowable is 0.68 at 19 s, 0.52 at 11 s, 0.54 at
12 s, 0.91 at 10 s, 1.40 at 14 s, 2.11 at 15 s, 0.29 at 20 s, 0.42 at 18 s,
1.70 at 13 s --
past about 0.75 the width is rounding (quote the bound as well), past 1 it
belongs to the batch and not to the class. Section 7.4 has the tables,
plus the leave-one-out check that shows how thin the margin is. Note the ends:
9.61 % at 10 s still sits inside what rounding alone allows at that denominator
(10.53 %); the other two exceed their own bound -- 10.35 % at 14 s against
7.41 %, in this batch only (the old window's three 14 s runs span 4.58 %,
inside it), and 14.58 % at 15 s against 6.90 %, where the same witness bucket
holds a 334 s and a 382.71 s pytest run (14.6 % apart).

Two costs stay real. The witness is quantised, and whole seconds is the whole
story: one reading is uncertain by 0.5 s, i.e. 0.5/n (2.4-5 % over a 10-21 s
denominator), and a ratio of two such readings by twice that, (n+0.5)/(n-0.5) --
4.9-10.5 %, and 21.1 % across a .5 boundary. And it drifts: when ``app/`` grows
enough to move mypy, the ratio shifts for reasons that have nothing to do with
speed, so a new window is owed at that point -- a scheduled event, not a random
one.

What this module offers is deliberately blunt: a ratio threshold set just above
the spread actually measured, so "it got faster" survives only if it clears the
noise. It does **not** model tail latency, queue time or cache state, and it
cannot tell "faster" from "slower" -- the ratio is direction-agnostic on
purpose, because the thing it guards is the *claim*, not the speed.

**One band, one population.** The band above was measured on GitHub runners. A
developer machine runs the same suite far slower, so feeding a local run into a
CI set reports a change that means nothing: on 2026-11-29 the local full suite
took 764.57 s, and against this window's CI minimum (285.99 s) the tool answers
"beyond the band: worth a look" at 2.67x -- a false signal, since no single
machine got slower. There is no way to detect that from the numbers, so keep one
invocation per population (this repo, 2026-11-30: CI job 286-465 s, local full
suite 668-765 s).

The spread is a property of the runner, not of the suite. Two consecutive local
runs of **identical** code took 764.57 s and 763.21 s -- 0.18 % apart -- while
fifteen CI runs of the same job spread 273.39 s to 465.12 s, 70 % apart, with the
suite growing 29 elements in the meantime and the runners' witness ranging from
10 s to 21 s. A band narrowed to fit the local numbers would call ordinary runner
noise a regression, which is the failure this constant exists to prevent; a band
widened to swallow everything would guard nothing. Hence one constant, calibrated
on the noisier population, and used only within it.
"""

from __future__ import annotations

import math
import statistics
import sys
from collections.abc import Sequence
from dataclasses import dataclass

#: Measured on the normalised metric below -- seconds per 1000 elements per
#: witness second. Fifteen ``backend-tests`` runs (2026-11-28 .. 12-01,
#: 273.39 s .. 465.12 s, witness 10 s .. 21 s) come out 3.1310 .. 3.8642, a
#: spread of 1.2342, so the band sits one notch above it:
#: ceil(1.2342 * 1.05, 0.05) == 1.30. On raw seconds those same runs spread
#: 1.70 and would need 1.80 -- that gap is what dividing the witness buys.
#: Lowering this below the measurements turns real noise into a "signal";
#: ``tests/test_ci_timing.py`` pins that it covers what was seen.
#: The third window (2026-12-03 .. 12-08, forty-two runs, closed at
#: ``f620ea5``) re-measured it: 2.9578 .. 3.7589, spread 1.270854. The
#: formula would ask for 1.35, but its minimum is a *single* reading -- the
#: next-lowest is 3.1390, 6.13 % away, past the 5 % that settles an end
#: (docs section 7.6). Skipping that end gives 3.7589 / 3.1390 == 1.197479,
#: i.e. 1.30 again, so the constant holds -- as a *lower bound*: a second
#: reading within 5 % of 2.9578 (<= 3.1057) would move it to 1.35. Forty-two
#: samples produced none, and the measured rate (1 in 42) is why the window
#: was closed on the stopping rule rather than on a confirmation.
NOISE_RATIO = 1.30


def _positive(name: str, value: float) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be finite and positive, got {value!r}")
    return number


@dataclass(frozen=True)
class Sample:
    """One pytest step from one CI run, with the two numbers that make runs comparable.

    ``elements`` removes suite growth -- that alone is what the old
    s/1000-elements metric did. ``witness`` removes the machine: a step in the
    *same job* that is blind to the code under test (``mypy app/`` -- CPU-bound,
    version pinned in ``requirements-dev.txt``, no cache in CI). Over fifteen
    runs the pytest time correlates +0.971 with it and moves only 3-6 % while it
    is held fixed, which is why a 1.30 band is usable where raw seconds needed
    1.75.

    Both numbers are required, not optional: a caller who has only a duration
    cannot reach :func:`is_noise` without saying how big the suite was and how
    fast the machine was. That is the point of the signature change.
    """

    seconds: float
    elements: int
    witness: float

    def __post_init__(self) -> None:
        _positive("seconds", self.seconds)
        _positive("witness", self.witness)
        if isinstance(self.elements, bool) or not isinstance(self.elements, int):
            raise TypeError(f"elements must be an int, got {type(self.elements).__name__}")
        if self.elements <= 0:
            raise ValueError(f"elements must be positive, got {self.elements!r}")


def normalise(sample: Sample) -> float:
    """Seconds per 1000 elements per witness second: dimensionless and machine-free.

    Both factors are load-bearing and neither implies the other. Dropping
    ``elements`` turns "we added tests" into "CI got slower"; dropping
    ``witness`` turns "we drew a faster runner" into the same thing.
    """
    return sample.seconds / sample.elements * 1000.0 / sample.witness


def change_ratio(baseline: float, current: float) -> float:
    """Return how far apart two normalised measurements are, as a ratio >= 1.0.

    Direction-agnostic: 3.4 -> 3.9 and 3.9 -> 3.4 both give ~1.15. Callers that
    need to know which way it went have to say so themselves -- this function
    exists to answer "is this difference distinguishable from noise", and the
    sign is not part of that answer.
    """
    a = _positive("baseline", baseline)
    b = _positive("current", current)
    return max(a, b) / min(a, b)


def is_noise(baseline: Sample, current: Sample, *, band: float = NOISE_RATIO) -> bool:
    """True when the two runs are within the measured noise band."""
    if band <= 1.0:
        raise ValueError(f"band must be > 1.0, got {band!r}")
    return change_ratio(normalise(baseline), normalise(current)) <= band


def summarise(samples: Sequence[Sample]) -> dict[str, float]:
    """n / min / median / max / spread of the normalised metric, plus the witness range.

    ``spread`` is ``max / min`` -- the same quantity :func:`is_noise` thresholds,
    so a whole window can be checked against the band without picking a baseline
    pair by hand (and picking one by hand is how a run gets called "faster").
    """
    for index, sample in enumerate(samples):
        if not isinstance(sample, Sample):
            raise TypeError(f"samples[{index}] must be a Sample, got {type(sample).__name__}")
    if not samples:
        raise ValueError("need at least one sample")
    values = [normalise(sample) for sample in samples]
    witnesses = [sample.witness for sample in samples]
    return {
        "n": float(len(values)),
        "min": min(values),
        "median": statistics.median(values),
        "max": max(values),
        "spread": max(values) / min(values),
        "witness_min": min(witnesses),
        "witness_max": max(witnesses),
    }


def main(argv: Sequence[str]) -> int:
    """Print a verdict for samples given as repeating ``seconds elements witness``."""
    if len(argv) < 3 or len(argv) % 3:
        print("usage: python scripts/ci_timing.py <seconds> <elements> <witness> [...]")
        print("  e.g. ci_timing.py 465.12 7074 21 273.39 7075 10")
        return 2

    samples: list[Sample] = []
    for index in range(0, len(argv), 3):
        seconds_token, elements_token, witness_token = argv[index : index + 3]
        try:
            seconds = float(seconds_token)
            elements = int(elements_token)
            witness = float(witness_token)
        except ValueError as exc:
            print(f"not a number: {exc}")
            return 2
        try:
            samples.append(Sample(seconds, elements, witness))
        except (TypeError, ValueError) as exc:
            print(f"bad sample: {exc}")
            return 2

    stats = summarise(samples)
    print(
        f"n={stats['n']:.0f}  min={stats['min']:.4f}  median={stats['median']:.4f}  "
        f"max={stats['max']:.4f}  spread={stats['spread']:.2f}x  band={NOISE_RATIO:.2f}x"
    )
    print(
        f"metric: s / 1000 elements / witness second   "
        f"(witness {stats['witness_min']:.0f}s..{stats['witness_max']:.0f}s)"
    )
    verdict = (
        "noise: this set of runs cannot support a faster/slower claim"
        if stats["spread"] <= NOISE_RATIO
        else "beyond the band: worth a look, with more than two runs"
    )
    print(verdict)
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main(sys.argv[1:]))
