"""One elevator car in the simulation (low-level design §3.2.5, rules R1–R7 of §3.1).

The car runs in continuous simulation time: every phase (moving, doors opening, transfer, doors closing)
has an exact end time, and `step(now, dt)` processes every phase that ends inside [now, now + dt].
Events therefore carry exact times; `dt` only sets how often the simulation looks at the car.

Where to go next is decided by the pure functions in stop_rules.py (shared with the C++ allocator).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from enum import Enum

from simulator.config import ElevatorSpec
from simulator.events import Event, EventKind
from simulator.motion import position_at
from simulator.stop_rules import departure_dir, next_stop, planned_stops, sign

PASSENGER_WEIGHT_KG = 80.0
_MAX_PHASES_PER_STEP = 10_000


class CarPhase(Enum):
    IDLE = "idle"                    # standing with doors closed (may still have a direction)
    MOVING = "moving"                # travelling to a committed target floor (R7)
    DOORS_OPENING = "doors_opening"
    TRANSFER = "transfer"            # passengers exit, then enter, one by one
    DOORS_CLOSING = "doors_closing"


@dataclass
class Passenger:
    request_id: str                  # current request id (changes on re-request)
    original_id: str                 # first request id (metrics)
    src: int
    dst: int
    request_time: float
    first_request_time: float
    weight_kg: float = PASSENGER_WEIGHT_KG
    pickup_time: float | None = None
    dropoff_time: float | None = None

    @property
    def direction(self) -> int:
        return sign(self.dst - self.src)


class Car:
    def __init__(self, spec: ElevatorSpec, rng: random.Random):
        self.spec = spec
        self._rng = rng
        self.floor = spec.initial_floor          # current floor, or last floor passed while moving
        self.direction = 0
        self.phase = CarPhase.IDLE
        self.riders: list[Passenger] = []
        self.waiting: list[Passenger] = []
        self._phase_start = 0.0
        self._phase_end = 0.0
        self._from_floor = spec.initial_floor
        self._target: int | None = None
        self._arrival_dir = 0
        self._transfer_s = 0.0
        self._not_fitting: list[Passenger] = []  # did not fit at the current stop
        self._left_behind: list[Passenger] = []  # released when the doors closed
        self._just_stopped = False

    # ---------- read-only state ----------

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def persons(self) -> int:
        return len(self.riders)

    @property
    def load_kg(self) -> float:
        return sum(p.weight_kg for p in self.riders)

    @property
    def target(self) -> int | None:
        """Floor the car is travelling to (MOVING only)."""
        return self._target

    def position(self, now: float) -> float:
        """Exact position in floors (for the GUI)."""
        if self.phase is not CarPhase.MOVING:
            return float(self.floor)
        return position_at(now - self._phase_start, self._from_floor, self._target,
                           self.spec.max_speed, self.spec.acceleration)

    def doors_open_fraction(self, now: float) -> float:
        """0 = closed, 1 = fully open (for the GUI)."""
        if self.phase is CarPhase.TRANSFER:
            return 1.0
        if self.phase not in (CarPhase.DOORS_OPENING, CarPhase.DOORS_CLOSING):
            return 0.0
        span = self._phase_end - self._phase_start
        progress = 1.0 if span <= 0 else min(1.0, max(0.0, (now - self._phase_start) / span))
        return progress if self.phase is CarPhase.DOORS_OPENING else 1.0 - progress

    def reported_floor(self, now: float) -> int:
        """Contract ElevatorState.floor: the current floor, or the last floor passed while moving."""
        if self.phase is not CarPhase.MOVING:
            return self.floor
        pos = self.position(now)
        return math.floor(pos + 1e-9) if self._target > self._from_floor else math.ceil(pos - 1e-9)

    # ---------- commands ----------

    def assign(self, passenger: Passenger) -> None:
        """R1: the passenger now has a pickup call on this car."""
        if not (self.spec.serves(passenger.src) and self.spec.serves(passenger.dst)):
            raise ValueError(f"{self.id} does not serve {passenger.src} and {passenger.dst}")
        self.waiting.append(passenger)

    def step(self, now: float, dt: float) -> list[Event]:
        """Advance the car from `now` to `now + dt`; return PICKUP/DROPOFF events (exact times)."""
        self._just_stopped = False
        events: list[Event] = []
        t_end = now + dt
        t = now
        for _ in range(_MAX_PHASES_PER_STEP):
            if self.phase is CarPhase.IDLE:
                if not self._start_next_move(t):
                    return events
                continue
            if self._phase_end > t_end:
                return events
            t = self._phase_end
            if self.phase is CarPhase.MOVING:
                self.floor, self._target = self._target, None
                self._begin(CarPhase.DOORS_OPENING, t, self.spec.door_open_s)
            elif self.phase is CarPhase.DOORS_OPENING:
                events += self._serve_stop(t)
                self._just_stopped = True
                self._begin(CarPhase.TRANSFER, t, self._transfer_s)
            elif self.phase is CarPhase.TRANSFER:
                self._begin(CarPhase.DOORS_CLOSING, t, self.spec.door_close_s)
            elif self.phase is CarPhase.DOORS_CLOSING:
                self._left_behind += self._not_fitting
                self._not_fitting = []
                self.phase = CarPhase.IDLE
        raise RuntimeError(f"{self.id}: too many phase changes in one step")

    # ---------- queries ----------

    def queue(self) -> list[int]:
        """Planned stop floors in order (R1–R3, R7), first = next stop. Empty = idle."""
        drops = [p.dst for p in self.riders]
        waiting = [(p.src, p.dst) for p in self.waiting]
        if self.phase is CarPhase.MOVING:
            return planned_stops(self.floor, self.direction, drops, waiting,
                                 target=self._target, arrival_dir=self._arrival_dir)
        if self.phase is CarPhase.DOORS_OPENING:          # this stop is not served yet
            return planned_stops(self.floor, self.direction, drops, waiting,
                                 target=self.floor, arrival_dir=self._arrival_dir)
        return planned_stops(self.floor, self.direction, drops, waiting)

    def to_state(self, now: float) -> dict:
        """Contract ElevatorState (keys in contract order)."""
        return {
            "elevator_id": self.id,
            "time_s": now,
            "floor": self.reported_floor(now),
            "queue": self.queue(),
            "persons": self.persons,
            "load_kg": self.load_kg,
        }

    def just_stopped(self) -> bool:
        """True if the doors finished opening during the last step."""
        return self._just_stopped

    def left_behind(self) -> list[Passenger]:
        """Passengers who did not fit, released when the doors closed. Cleared on read."""
        out, self._left_behind = self._left_behind, []
        return out

    # ---------- internals ----------

    def _begin(self, phase: CarPhase, t: float, duration: float) -> None:
        self.phase = phase
        self._phase_start = t
        self._phase_end = t + duration

    def _start_next_move(self, t: float) -> bool:
        drops = [p.dst for p in self.riders]
        waiting = [(p.src, p.dst) for p in self.waiting]
        nxt = next_stop(self.floor, self.direction, drops, waiting, at_rest=True)
        if nxt is None:
            self.direction = 0
            return False
        target, arrival_dir = nxt
        self._arrival_dir = arrival_dir
        if target == self.floor:
            self.direction = arrival_dir
            self._begin(CarPhase.DOORS_OPENING, t, self.spec.door_open_s)
        else:
            self.direction = sign(target - self.floor)
            self._from_floor, self._target = self.floor, target
            self._begin(CarPhase.MOVING, t, self.spec.travel_time(self.floor, target))
        return True

    def _serve_stop(self, t: float) -> list[Event]:
        """Doors are fully open at time t: exits first, then entries (R4, R5)."""
        events = []
        exits = [p for p in self.riders if p.dst == self.floor]
        self.riders = [p for p in self.riders if p.dst != self.floor]
        for p in exits:
            p.dropoff_time = t
            events.append(self._event(p, t, EventKind.DROPOFF))

        dep = departure_dir(self.floor, self._arrival_dir, [p.dst for p in self.riders],
                            [(p.src, p.dst) for p in self.waiting])
        here = [p for p in self.waiting if p.src == self.floor and dep != 0 and p.direction == dep]
        self.waiting = [p for p in self.waiting if p not in here]
        boarders = []
        for p in here:
            if self._has_room_for(p):
                p.pickup_time = t
                self.riders.append(p)
                boarders.append(p)
                events.append(self._event(p, t, EventKind.PICKUP))
            else:
                self._not_fitting.append(p)
        self.direction = dep
        self._transfer_s = sum(self.spec.boarding.draw(self._rng) for _ in range(len(exits) + len(boarders)))
        return events

    def _has_room_for(self, p: Passenger) -> bool:
        return (self.persons + 1 <= self.spec.max_persons
                and self.load_kg + p.weight_kg <= self.spec.max_weight_kg)

    def _event(self, p: Passenger, t: float, kind: EventKind) -> Event:
        return Event(p.request_id, t, p.src, p.dst, self.id, kind, self.floor)
