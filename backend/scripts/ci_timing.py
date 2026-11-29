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

What this module offers is deliberately blunt: a ratio threshold set just above
the spread actually measured, so "it got faster" survives only if it clears the
noise. It does **not** model tail latency, queue time or cache state, and it
cannot tell "faster" from "slower" -- the ratio is direction-agnostic on
purpose, because the thing it guards is the *claim*, not the speed.

**One band, one population.** The band above was measured on GitHub runners. A
developer machine runs the same suite far slower, so feeding a local run into a
CI set reports a change that means nothing: on 2026-11-29 the local full suite
took 764.57 s against the 294.36-442.46 s CI set, and the tool answered
"beyond the band: worth a look" at 2.60x -- a false signal, since no single
machine got slower. There is no way to detect that from the numbers, so keep
one invocation per population (this repo, 2026-11-29: CI job 294-442 s, local
full suite 680-765 s).

The spread is a property of the runner, not of the suite. Two consecutive local
runs of **identical** code took 764.57 s and 763.21 s -- 0.18 % apart -- while
two CI runs of the same job over near-identical commits took 294.36 s and
442.46 s, 50 % apart. A band narrowed to fit the local numbers would call
ordinary runner noise a regression, which is the failure this constant exists to
prevent; a band widened to swallow everything would guard nothing. Hence one
constant, calibrated on the noisier population, and used only within it.
"""

from __future__ import annotations

import math
import statistics
import sys
from collections.abc import Sequence

#: Observed spread is 1.50x (294.36 s <-> 442.46 s), so the band sits one notch
#: above it. Lowering this below the measurements turns real noise into a
#: "signal"; ``tests/test_ci_timing.py`` pins that it covers what was seen.
NOISE_RATIO = 1.6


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
