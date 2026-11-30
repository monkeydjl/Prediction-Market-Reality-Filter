"""A declared ``datetime`` in a response model decides nothing about its offset.

Audit 53.191. The census in 53.185 split ``app/`` by module and left one bucket
unexamined: "``app/models`` 5". Measured, those five are prose:

    $ grep -rn "isoformat()" app/models --include=*.py | wc -l     ->  5
    $ python -c "ast walk app/models/event.py, Call(.isoformat)"    ->  0

All five live inside docstrings that record earlier fixes (``last_update`` on
the overlay payload, ``PredictionTimelineSnapshot.timestamp``, the
``_fixture_payload`` keys, ``MatchAnalysisHistory`` entry). None of them is a
call. This is 53.185's own rule -- lines are not call sites -- applied to the
one module bucket where the count is *entirely* prose.

The channel the note was actually pointing at has no call sites by construction:
a field declared ``captured_at: datetime | None`` is rendered by pydantic or
``jsonable_encoder``, so no source line formats anything (53.183's third rung).
The population is therefore not "code that formats" but "declared datetime
fields on models that go out as bodies" -- and that is countable at runtime by
walking ``route.response_model``.

Counted today: 187 routes bind a response model. Of those, **106** bind a
pydantic class and **81** bind a bare ``dict[str, Any]`` / ``list[dict]``
annotation -- the second group declares no fields at all, so nothing about it is
enumerable here; its timestamps are only checkable on the wire, family by family
(``test_kernel_timestamp_wire``, ``test_service_timestamp_wire``, and the four
``/sport-markets`` bodies in ``test_sport_market_routes``). Of the 106, exactly
**one** model tree declares a datetime field --

    GET /api/sport-markets/snapshots/{match_id}
        -> MarketSnapshotsResponse.series[].snapshots[].captured_at

-- and its offset is already proved on the wire by
``test_sport_market_routes.py::test_snapshots_body_timestamps_carry_an_offset``.
So this file adds no offset assertion of its own; duplicating that one would
prove nothing new.

What no test did was pin the *inventory*. A second model with a datetime field
could be added tomorrow and every existing guard would stay green: the offset
tests are per-route, and nothing enumerates which routes have a datetime field
to begin with. That is the hole this file closes -- set equality, so an addition
and a removal both redden, and the message names which one happened.

The walk is on live objects, deliberately: ``model_fields`` is what pydantic
will serialise, so a field that exists only in a docstring cannot be counted and
a field that exists only in the annotation cannot be missed.
"""

from __future__ import annotations

import datetime as dt
import pathlib
from typing import Any

from fastapi.routing import APIRoute
from pydantic import BaseModel

#: ``(route path, dotted field path)`` -> the test that proves the offset travels.
#: Paths are the templated route paths FastAPI registers, not the URLs a caller
#: builds, so they stay stable across fixture ids.
REVIEWED: dict[tuple[str, str], str] = {
    ("/api/sport-markets/snapshots/{match_id}", "series.snapshots.captured_at"): (
        "test_sport_market_routes.py::test_snapshots_body_timestamps_carry_an_offset"
    ),
}

#: Routes that bind a pydantic model today (106). A lower bound, not the exact
#: number: it may grow freely, and it only fails if the route table stops being
#: walkable (the failure mode that would make every assertion below pass over an
#: empty set).
MIN_MODEL_ROUTES = 90


def _datetime_fields(
    model: type[BaseModel],
    prefix: str = "",
    seen: tuple[type[BaseModel], ...] = (),
) -> dict[str, Any]:
    """Dotted field paths whose annotation is, or contains, a ``datetime``.

    ``seen`` is the path from the root, not a global visited set: a model reached
    twice through different parents must be reported under both paths, while a
    model that contains itself must terminate.
    """
    found: dict[str, Any] = {}
    if model in seen:
        return found
    for name, field in model.model_fields.items():
        annotation = field.annotation
        parts = (annotation, *getattr(annotation, "__args__", ()))
        if any(part is dt.datetime for part in parts if isinstance(part, type)):
            found[prefix + name] = annotation
        for part in parts:
            if isinstance(part, type) and issubclass(part, BaseModel):
                found.update(
                    _datetime_fields(part, f"{prefix}{name}.", (*seen, model))
                )
    return found


def _model_routes(app: Any) -> list[APIRoute]:
    """Routes whose ``response_model`` is a pydantic class, not a bare annotation.

    ``response_model=dict[str, Any]`` is legitimate in FastAPI and 81 routes use
    it; it produces a ``response_model`` object that is a generic alias, not a
    class, so ``model_fields`` would raise. Filtering here keeps that a property
    of the population rather than an exception inside the walker.
    """
    routes = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        model = route.response_model
        if isinstance(model, type) and issubclass(model, BaseModel):
            routes.append(route)
    return routes


def _inventory(app: Any) -> dict[tuple[str, str], Any]:
    rows: dict[tuple[str, str], Any] = {}
    for route in _model_routes(app):
        for field_path, annotation in _datetime_fields(route.response_model).items():
            rows[(route.path, field_path)] = annotation
    return rows


def test_the_inventory_is_exactly_what_was_reviewed():
    """Set equality, not a count: additions and removals are different failures."""
    from app.main import app

    rows = _inventory(app)
    new = sorted(set(rows) - set(REVIEWED))
    gone = sorted(set(REVIEWED) - set(rows))
    assert not new and not gone, (
        "datetime-annotated response fields that nobody has reviewed: "
        f"{new}; reviewed but no longer published: {gone}. "
        "A new one needs an offset assertion on the wire before it is added to "
        "REVIEWED (see test_sport_market_routes.py for the pattern)."
    )


def test_the_scan_really_walked_the_app():
    """Anti-vacuity: the inventory above is only meaningful over a populated table."""
    from app.main import app

    routes = _model_routes(app)
    assert len(routes) >= MIN_MODEL_ROUTES, (
        f"only {len(routes)} routes bind a response model; the inventory would "
        "pass over a near-empty set"
    )


def test_the_walker_reaches_through_nesting():
    """Positive control: the only real field sits two levels down."""

    class Leaf(BaseModel):
        at: dt.datetime | None
        later: dt.datetime
        note: str

    class Middle(BaseModel):
        leaves: list[Leaf]

    class Root(BaseModel):
        middle: Middle

    found = _datetime_fields(Root)
    assert set(found) == {"middle.leaves.at", "middle.leaves.later"}
    assert found["middle.leaves.later"] is dt.datetime


def test_a_self_containing_model_terminates():
    """The cycle guard, so ``seen`` is load-bearing rather than decorative."""

    class Node(BaseModel):
        at: dt.datetime
        child: Node | None = None

    assert set(_datetime_fields(Node)) == {"at"}


def test_every_reviewed_entry_points_at_a_test_that_exists():
    """A stale pointer would read as "covered" long after the guard was renamed."""
    here = pathlib.Path(__file__).parent
    for (path, field_path), target in REVIEWED.items():
        filename, _, function = target.partition("::")
        source = (here / filename).read_text(encoding="utf-8")
        assert f"def {function}(" in source, (
            f"{path} / {field_path}: {filename} has no {function}"
        )
