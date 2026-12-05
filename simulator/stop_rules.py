"""The stop-order rules R1–R3 and R7 of docs/03_low_level_design.md §3.1, as pure functions.

These functions decide WHERE a car goes next. The Python `Car` uses them to move, and the C++
`CarModel` must implement exactly the same logic for its dry run (docs/05_allocation_method.md §5.3).
`tests/shared/stop_order_cases.json` holds cases that both sides must pass.

Vocabulary
- drops:   destination floors of the passengers on board (drop-off calls).
- waiting: (src, dst) of passengers assigned to the car but not picked up yet (pickup calls).
           A pickup call has a direction dir = sign(dst − src).
- d:       the car's direction: +1 up, −1 down, 0 none (idle).
- at rest: the car is standing at `pos` with doors closed (not moving). Only then can a call at `pos`
           itself make it (re)open its doors.
"""
from __future__ import annotations

from typing import Iterable, Sequence

Pair = tuple[int, int]          # (src, dst)


def sign(x: float) -> int:
    return (x > 0) - (x < 0)


def pickup_dir(p: Pair) -> int:
    return sign(p[1] - p[0])


def next_stop(pos: int, d: int, drops: Sequence[int], waiting: Sequence[Pair],
              at_rest: bool = True) -> tuple[int, int] | None:
    """Next floor to stop at, and the direction the car has when it arrives there. None = no calls (idle).

    Rules (in this order):
    1. Idle (d = 0): a pickup at `pos` → stop at `pos` (arrival direction 0).
       Otherwise head for the nearest call floor (tie → the upper one) and continue as in 2 with that direction.
    2. Direction d: stop at the nearest floor ahead with a drop-off, or with a pickup whose dir == d
       (when at rest, a dir == d pickup at `pos` itself counts as ahead).
       If there is none but there are other calls ahead (pickups with dir == −d), go to the FARTHEST of them:
       that is the turning point.
    3. Nothing ahead in d: reverse and apply 2 with −d (at rest, a dir == −d pickup at `pos` now counts).
    """
    call_floors = list(drops) + [p[0] for p in waiting]
    if not call_floors:
        return None

    if d == 0:
        if any(p[0] == pos for p in waiting):
            return pos, 0
        target = min(call_floors, key=lambda f: (abs(f - pos), -f))     # nearest, tie → upper
        d = sign(target - pos)

    for direction in (d, -d):
        found = _stop_in_direction(pos, direction, drops, waiting, at_rest)
        if found is not None:
            return found, direction
    # only possible if every call is a drop-off at pos (cannot happen for valid passengers)
    return None


def _stop_in_direction(pos: int, d: int, drops: Sequence[int], waiting: Sequence[Pair],
                       at_rest: bool) -> int | None:
    def ahead(f: int) -> bool:
        return (f - pos) * d > 0

    same = [f for f in drops if ahead(f)]
    same += [p[0] for p in waiting
             if pickup_dir(p) == d and (ahead(p[0]) or (at_rest and p[0] == pos))]
    if same:
        return min(same, key=lambda f: abs(f - pos))
    others = [p[0] for p in waiting if ahead(p[0])]           # pickups ahead going the other way
    if others:
        return max(others, key=lambda f: abs(f - pos))        # turning point
    return None


def departure_dir(f: int, arrival_dir: int, drops: Sequence[int], waiting: Sequence[Pair]) -> int:
    """Direction the car leaves floor f with; pickups at f with this direction board here.

    `drops` must already exclude the passengers who exit at f.
    - Arrived moving (d ≠ 0): keep d if a dir == d pickup waits at f or any call is ahead in d;
      else turn to −d if a dir == −d pickup waits at f (turning point); else 0.
    - Arrived from idle (d = 0): up if an up pickup waits at f, else down if a down pickup waits, else 0.
    """
    here = [pickup_dir(p) for p in waiting if p[0] == f]
    d = arrival_dir
    if d != 0:
        ahead = any((x - f) * d > 0 for x in drops) or any((p[0] - f) * d > 0 for p in waiting)
        if d in here or ahead:
            return d
        return -d if -d in here else 0
    if 1 in here:
        return 1
    if -1 in here:
        return -1
    return sign(drops[0] - f) if drops else 0


def planned_stops(floor: int, direction: int, drops: Iterable[int], waiting: Iterable[Pair],
                  target: int | None = None, arrival_dir: int | None = None,
                  max_stops: int = 10_000) -> list[int]:
    """All future stops, in order, if no new passengers arrive and everyone fits (no capacity limit).

    - At rest at `floor` with `direction`: target=None.
    - Moving (R7): `target` is the floor the car is committed to; `arrival_dir` its direction of travel.
      The car stops there first, whatever calls appear on the way.
    - Doors opening at `floor` (not served yet): target=floor, arrival_dir = direction it arrived with.
    """
    drops = list(drops)
    waiting = list(waiting)
    if target is not None:
        f, arr = target, arrival_dir if arrival_dir is not None else (sign(target - floor) or direction)
    else:
        nxt = next_stop(floor, direction, drops, waiting, at_rest=True)
        if nxt is None:
            return []
        f, arr = nxt

    stops: list[int] = []
    for _ in range(max_stops):
        stops.append(f)
        drops = [x for x in drops if x != f]
        dep = departure_dir(f, arr, drops, waiting)
        boarding = [p for p in waiting if p[0] == f and dep != 0 and pickup_dir(p) == dep]
        waiting = [p for p in waiting if p not in boarding]
        drops += [p[1] for p in boarding]
        nxt = next_stop(f, dep, drops, waiting, at_rest=True)
        if nxt is None:
            return stops
        f, arr = nxt
    raise RuntimeError("planned_stops did not finish; the rules loop")
