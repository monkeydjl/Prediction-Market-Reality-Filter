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

Ten green ``main`` runs later the picture is wider, not narrower. The window
that set the current band (2026-11-28 -> 11-30; extremes and their neighbours,
full ten rows in ``docs/ops/CI_TIMING.md`` appendix A):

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
settle it. Across thirteen runs, the pytest step correlates +0.978 with the mypy
step (pure CPU, 12-21 s) and +0.941 with "Install backend dependencies" (pure
network, blind to the code under test), and *within* a fixed mypy value the
pytest time moves by 3-6 % -- against 63 % across all thirteen. So the clumps in
the distribution mirror the quantised machine speed, not a hardware generation.
The runner name is a fresh "GitHub Actions 1000003xxx" every run and the only
label is "ubuntu-latest", so the machine cannot be identified after the fact; it
can only be pinned up front (a larger or self-hosted runner is a different
population, and would need a new window).

``docs/ops/CI_TIMING.md`` section 7 keeps the alternative that follows from this
measurement -- divide the pytest step by an in-run witness and the spread falls
from 1.63 to 1.19 -- together with the three reasons it is not implemented yet
(witness quantisation, witness immunity, and a window that would have to be
reopened).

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
machine got slower. There is no way to detect that from the numbers, so keep
one invocation per population (this repo, 2026-11-30: CI job 286-465 s, local
full suite 668-765 s).

The spread is a property of the runner, not of the suite. Two consecutive local
runs of **identical** code took 764.57 s and 763.21 s -- 0.18 % apart -- while
ten CI runs of the same job spread 285.99 s to 465.12 s, 63 % apart, without the
element count moving once. A band narrowed to fit the local numbers would call
ordinary runner noise a regression, which is the failure this constant exists to
prevent; a band widened to swallow everything would guard nothing. Hence one
constant, calibrated on the noisier population, and used only within it.
"""

from __future__ import annotations

import math
import statistics
import sys
from collections.abc import Sequence

#: Observed spread is 1.626x (285.99 s <-> 465.12 s, i.e. 40.43 <-> 65.75 per
#: 1000 elements over the ten-run window below), so the band sits one notch
#: above it: ceil(1.626 * 1.05, 0.05) == 1.75. Lowering this below the
#: measurements turns real noise into a "signal"; ``tests/test_ci_timing.py``
#: pins that it covers what was seen.
NOISE_RATIO = 1.75


def _positive(name: str, value: float) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be finite and positive, got {value!r}")
    return number


def change_ratio(baseline: float, current: float) -> float:
    """Return how far apart two durations are, as a ratio >= 1.0.

    Direction-agnostic: 294 -> 442 and 442 -> 294 both give ~1.50. Callers that
    need to know which way it went have to say so themselves -- this function
    exists to answer "is this difference distinguishable from noise", and the
    sign is not part of that answer.
    """
    a = _positive("baseline", baseline)
    b = _positive("current", current)
    return max(a, b) / min(a, b)


def is_noise(baseline: float, current: float, *, band: float = NOISE_RATIO) -> bool:
    """True when the two durations are within the measured noise band."""
    if band <= 1.0:
        raise ValueError(f"band must be > 1.0, got {band!r}")
    return change_ratio(baseline, current) <= band


def summarise(samples: Sequence[float]) -> dict[str, float]:
    """min / median / max / spread of a job's durations.

    ``spread`` is ``max / min`` -- the same quantity :func:`is_noise` thresholds,
    so a set of runs can be checked against the band without picking a baseline
    pair by hand (and picking one by hand is how a run gets called "faster").
    """
    values = [_positive(f"samples[{index}]", value) for index, value in enumerate(samples)]
    if not values:
        raise ValueError("need at least one sample")
    return {
        "n": float(len(values)),
        "min": min(values),
        "median": statistics.median(values),
        "max": max(values),
        "spread": max(values) / min(values),
    }


def main(argv: Sequence[str]) -> int:
    """Print a verdict for the durations given on the command line."""
    if len(argv) < 2:
        print("usage: python scripts/ci_timing.py <seconds> <seconds> [...]")
        return 2
    try:
        samples = [float(token) for token in argv]
    except ValueError as exc:
        print(f"not a number: {exc}")
        return 2

    stats = summarise(samples)
    print(
        f"n={stats['n']:.0f}  min={stats['min']:.1f}s  median={stats['median']:.1f}s  "
        f"max={stats['max']:.1f}s  spread={stats['spread']:.2f}x  band={NOISE_RATIO:.2f}x"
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
