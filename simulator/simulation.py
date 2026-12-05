"""The simulation engine (low-level design §3.2.6).

Time advances in ticks of `dt`. One tick [t0, t1):
1. dispatch every pending request with time_s <= t0, in (time_s, request_id) order (contract §11, R6):
   send the state of every car, send the request, assign the passenger, write ASSIGN (at the request time);
2. advance every car to t1 (cars run in continuous time, so PICKUP / DROPOFF carry exact times);
3. send the state of every car that stopped during the tick;
4. passengers who did not fit into a departing car send a re-request "<original_id>-<n>" at t1.

The car RNGs are `random.Random(seed * 1000 + car_index)`, so one car's boarding draws do not depend on the others.
"""
from __future__ import annotations

import heapq
import math
import random
from dataclasses import dataclass, field
from typing import Protocol

from simulator.allocator_client import AllocatorClient
from simulator.car import Car, CarPhase, Passenger
from simulator.config import SimulationConfig
from simulator.events import Event, EventKind
from simulator.output import OutputWriter
from simulator.requests_io import TIME_DECIMALS, Request

_EPS = 1e-9


@dataclass
class SimulationResult:
    passengers: list[Passenger]                  # one per request (re-requests included), in dispatch order
    rerequest_links: dict[str, str] = field(default_factory=dict)   # new request_id -> original request_id
    end_time: float = 0.0
    completed: bool = True                       # False if stopped by max_time_s before everyone arrived


class SimulationObserver(Protocol):
    """Watches a run (e.g. the GUI). May also define `should_stop() -> bool` to end the run early."""
    def on_tick(self, sim: "Simulation") -> None: ...
    def on_event(self, event: Event) -> None: ...


class Simulation:
    def __init__(self, config: SimulationConfig, requests: list[Request], allocator: AllocatorClient,
                 output: OutputWriter, dt: float = 0.1, max_time_s: float | None = None,
                 observer: SimulationObserver | None = None):
        if dt <= 0:
            raise ValueError("dt must be > 0")
        self.config = config
        self.allocator = allocator
        self.output = output
        self.dt = dt
        self.max_time_s = max_time_s
        self.observer = observer
        self.cars = [Car(spec, random.Random(config.seed * 1000 + i))
                     for i, spec in enumerate(config.building.elevators)]
        self._car_by_id = {c.id: c for c in self.cars}
        self._pending: list[Request] = list(requests)
        heapq.heapify(self._pending)
        self._origin: dict[str, tuple[str, float]] = {}   # request_id -> (original id, first request time)
        self._rerequests: dict[str, int] = {}             # original id -> re-requests so far
        self.passengers: list[Passenger] = []
        self.links: dict[str, str] = {}
        self._tick = 0
        self.now = 0.0
        self._started = False

    # ---------- public ----------

    def run(self) -> SimulationResult:
        while not self.is_done():
            if self.max_time_s is not None and self.now >= self.max_time_s - _EPS:
                return self._result(completed=False)
            self.step()
            if self._observer_wants_stop():
                return self._result(completed=False)
        return self._result(completed=True)

    def _observer_wants_stop(self) -> bool:
        should_stop = getattr(self.observer, "should_stop", None)
        return bool(should_stop and should_stop())

    def step(self) -> None:
        if not self._started:
            self.allocator.configure(self.config.raw)
            self._started = True
        if self.observer is None:
            self._skip_idle_ticks()
        t0 = self.now
        t1 = round((self._tick + 1) * self.dt, 9)          # no float drift over many ticks
        self._dispatch_due(t0)
        for car in self.cars:
            for event in car.step(t0, t1 - t0):
                self._emit(event)
        for car in self.cars:
            if car.just_stopped():
                self.allocator.report_state(car.to_state(t1))
        for car in self.cars:
            for p in car.left_behind():
                self._rerequest(p, t1)
        self._tick += 1
        self.now = t1
        if self.observer is not None:
            self.observer.on_tick(self)

    def is_done(self) -> bool:
        return not self._pending and all(self._car_idle(c) for c in self.cars)

    # ---------- internals ----------

    def _dispatch_due(self, t0: float) -> None:
        while self._pending and self._pending[0].time_s <= t0 + _EPS:
            req = heapq.heappop(self._pending)
            for car in self.cars:
                self.allocator.report_state(car.to_state(t0))
            elevator_id = self.allocator.request(req)
            original_id, first_time = self._origin.get(req.request_id, (req.request_id, req.time_s))
            p = Passenger(req.request_id, original_id, req.src, req.dst, req.time_s, first_time)
            self._car_by_id[elevator_id].assign(p)
            self.passengers.append(p)
            self._emit(Event(req.request_id, req.time_s, req.src, req.dst, elevator_id, EventKind.ASSIGN, req.src))

    def _rerequest(self, p: Passenger, t: float) -> None:
        """Contract: a passenger who did not fit sends a new Request (new id) when the car leaves."""
        n = self._rerequests.get(p.original_id, 1) + 1
        self._rerequests[p.original_id] = n
        new_id = f"{p.original_id}-{n}"
        self._origin[new_id] = (p.original_id, p.first_request_time)
        self.links[new_id] = p.original_id
        self.output.write_link(new_id, p.original_id)
        heapq.heappush(self._pending, Request(round(t, TIME_DECIMALS), new_id, p.src, p.dst))

    def _emit(self, event: Event) -> None:
        self.output.write(event)
        if self.observer is not None:
            self.observer.on_event(event)

    def _skip_idle_ticks(self) -> None:
        """Nothing moves and the next request is later: jump to the tick that dispatches it (same result)."""
        if self._pending and all(self._car_idle(c) for c in self.cars):
            k = math.ceil(self._pending[0].time_s / self.dt - _EPS)
            if k > self._tick:
                self._tick = k
                self.now = round(k * self.dt, 9)

    @staticmethod
    def _car_idle(car: Car) -> bool:
        return car.phase is CarPhase.IDLE and not car.riders and not car.waiting

    def _result(self, completed: bool) -> SimulationResult:
        return SimulationResult(list(self.passengers), dict(self.links), self.now, completed)
