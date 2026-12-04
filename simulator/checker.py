"""Invariant checker for any simulation run (testing strategy §4.5).

Given the config, the requests and the simulator output, check rules that must hold in EVERY run,
so it works on long random runs where nobody knows the expected answer. It depends only on the
contract files, so it can also check other teams' outputs.

Rules:
1. Every request has exactly one ASSIGN, at its time_s, at floor = src; rows match the request's src/dst.
2. ASSIGN ≤ PICKUP < DROPOFF; PICKUP at src, DROPOFF at dst; same car as the ASSIGN; at most one of each.
3. The assigned car exists and serves both src and dst.
4. Every passenger (following re-request links) is delivered exactly once.
5. Replaying PICKUP/DROPOFF, no car ever exceeds max_persons or max_weight_kg (80 kg per passenger).
   At equal times exits are applied before entries (passengers exit first, LLD rule R4).
6. A car is never at two floors at the same time, and consecutive stops at different floors are at
   least door_close + travel_time + door_open apart (minus a tolerance for the simulator's time step).
7. Rows are sorted by time_s.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from simulator.config import SimulationConfig
from simulator.events import Event, EventKind
from simulator.requests_io import Request

PASSENGER_WEIGHT_KG = 80.0
RULE_NAMES = {
    1: "one ASSIGN per request",
    2: "PICKUP/DROPOFF consistent",
    3: "car serves src and dst",
    4: "every passenger delivered once",
    5: "capacity never exceeded",
    6: "car motion is physically possible",
    7: "rows sorted by time",
}
_TIME_EPS = 1e-3          # times are written with 2 decimals


@dataclass(frozen=True)
class Violation:
    rule: int
    request_id: str | None
    message: str

    def __str__(self) -> str:
        who = f"{self.request_id}: " if self.request_id else ""
        return f"[rule {self.rule}] {who}{self.message}"


@dataclass
class CheckReport:
    passengers: int
    violations: list[Violation] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.violations

    def rules_broken(self) -> set[int]:
        return {v.rule for v in self.violations}

    def summary(self, max_lines: int = 30) -> str:
        if self.ok:
            return f"OK: {self.passengers} passengers, all {len(RULE_NAMES)} rules hold."
        lines = [f"FAILED: {len(self.violations)} violation(s) in {self.passengers} passengers"]
        for rule in sorted(self.rules_broken()):
            n = sum(v.rule == rule for v in self.violations)
            lines.append(f"  rule {rule} ({RULE_NAMES[rule]}): {n}")
        lines += [f"  {v}" for v in self.violations[:max_lines]]
        if len(self.violations) > max_lines:
            lines.append(f"  ... and {len(self.violations) - max_lines} more")
        return "\n".join(lines)


def check_run(config: SimulationConfig, requests: list[Request], events: list[Event],
              links: dict[str, str] | None = None, tolerance_s: float = 0.1) -> CheckReport:
    """`links`: re-request id → original request id. `tolerance_s`: slack for rule 6 (the simulator's dt)."""
    checker = _Checker(config, requests, events, links or {}, tolerance_s)
    checker.run()
    return CheckReport(passengers=len(requests), violations=checker.violations)


class _Checker:
    def __init__(self, config, requests, events, links, tolerance_s):
        self.building = config.building
        self.requests = requests
        self.events = events
        self.links = links
        self.tol = tolerance_s
        self.req_by_id = {r.request_id: r for r in requests}
        self.violations: list[Violation] = []
        # request_id -> kind -> events
        self.by_id: dict[str, dict[EventKind, list[Event]]] = defaultdict(lambda: defaultdict(list))
        for e in events:
            self.by_id[e.request_id][e.kind].append(e)

    def add(self, rule: int, request_id: str | None, message: str) -> None:
        self.violations.append(Violation(rule, request_id, message))

    def run(self) -> None:
        self._check_sorted()
        self._check_links()
        for r in self.requests:
            if r.request_id not in self.by_id:
                self.add(1, r.request_id, "no ASSIGN row")
        for rid, kinds in self.by_id.items():
            self._check_request(rid, kinds)
        self._check_delivered()
        self._check_cars()

    # ---------- rule 7 ----------
    def _check_sorted(self) -> None:
        for prev, cur in zip(self.events, self.events[1:]):
            if cur.time_s < prev.time_s:
                self.add(7, cur.request_id, f"row at t={cur.time_s} comes after t={prev.time_s}")

    # ---------- links ----------
    def _check_links(self) -> None:
        for new, orig in self.links.items():
            if orig not in self.req_by_id:
                self.add(4, new, f"linked to unknown original request {orig!r}")

    def _base_request(self, rid: str) -> Request | None:
        if rid in self.req_by_id:
            return self.req_by_id[rid]
        return self.req_by_id.get(self.links.get(rid, ""))

    # ---------- rules 1, 2, 3 ----------
    def _check_request(self, rid: str, kinds: dict[EventKind, list[Event]]) -> None:
        base = self._base_request(rid)
        if base is None:
            self.add(1, rid, "events for a request_id that is neither in requests.csv nor in links")
            return
        for evs in kinds.values():
            for e in evs:
                if (e.src, e.dst) != (base.src, base.dst):
                    self.add(1, rid, f"{e.kind.value} row has src/dst {e.src}->{e.dst}, "
                                     f"request is {base.src}->{base.dst}")

        assigns = kinds[EventKind.ASSIGN]
        if len(assigns) != 1:
            self.add(1, rid, f"{len(assigns)} ASSIGN rows (expected 1)")
            if not assigns:
                return
        a = assigns[0]
        is_original = rid in self.req_by_id
        if is_original and abs(a.time_s - base.time_s) > _TIME_EPS:
            self.add(1, rid, f"ASSIGN at t={a.time_s}, request time is {base.time_s}")
        if not is_original and a.time_s < base.time_s - _TIME_EPS:
            self.add(1, rid, f"re-request ASSIGN at t={a.time_s} is before the original request")
        if a.floor != base.src:
            self.add(1, rid, f"ASSIGN floor {a.floor} != src {base.src}")

        try:
            spec = self.building.elevator(a.elevator_id)
        except KeyError:
            self.add(3, rid, f"unknown elevator {a.elevator_id!r}")
            return
        if not (spec.serves(base.src) and spec.serves(base.dst)):
            self.add(3, rid, f"{a.elevator_id} does not serve both {base.src} and {base.dst}")

        picks, drops = kinds[EventKind.PICKUP], kinds[EventKind.DROPOFF]
        if len(picks) > 1 or len(drops) > 1:
            self.add(2, rid, f"{len(picks)} PICKUP and {len(drops)} DROPOFF rows (expected at most 1 each)")
        for e in picks + drops:
            if e.elevator_id != a.elevator_id:
                self.add(2, rid, f"{e.kind.value} by {e.elevator_id}, but assigned to {a.elevator_id}")
        if drops and not picks:
            self.add(2, rid, "DROPOFF without PICKUP")
        if picks:
            p = picks[0]
            if p.floor != base.src:
                self.add(2, rid, f"PICKUP at floor {p.floor}, src is {base.src}")
            if p.time_s < a.time_s - _TIME_EPS:
                self.add(2, rid, f"PICKUP at t={p.time_s} before ASSIGN at t={a.time_s}")
        if drops:
            d = drops[0]
            if d.floor != base.dst:
                self.add(2, rid, f"DROPOFF at floor {d.floor}, dst is {base.dst}")
            if picks and d.time_s <= picks[0].time_s:
                self.add(2, rid, f"DROPOFF at t={d.time_s} not after PICKUP at t={picks[0].time_s}")

    # ---------- rule 4 ----------
    def _check_delivered(self) -> None:
        chains: dict[str, list[str]] = defaultdict(list)
        for new, orig in self.links.items():
            chains[orig].append(new)
        for r in self.requests:
            ids = [r.request_id, *chains[r.request_id]]
            delivered = sum(1 for i in ids
                            if i in self.by_id and self.by_id[i][EventKind.DROPOFF])
            if delivered == 0:
                self.add(4, r.request_id, "passenger never delivered")
            elif delivered > 1:
                self.add(4, r.request_id, f"passenger delivered {delivered} times")

    # ---------- rules 5, 6 ----------
    def _check_cars(self) -> None:
        per_car: dict[str, list[Event]] = defaultdict(list)
        for e in self.events:
            if e.kind is not EventKind.ASSIGN:
                per_car[e.elevator_id].append(e)
        for car_id, evs in per_car.items():
            try:
                spec = self.building.elevator(car_id)
            except KeyError:
                continue                                   # already reported as rule 3
            self._check_capacity(spec, evs)
            self._check_motion(spec, evs)

    def _check_capacity(self, spec, evs: list[Event]) -> None:
        # exits before entries at the same moment
        order = sorted(evs, key=lambda e: (e.time_s, e.kind is EventKind.PICKUP))
        persons = 0
        for e in order:
            persons += 1 if e.kind is EventKind.PICKUP else -1
            persons = max(persons, 0)                      # DROPOFF without PICKUP is rule 2
            if persons > spec.max_persons or persons * PASSENGER_WEIGHT_KG > spec.max_weight_kg:
                self.add(5, e.request_id,
                         f"{spec.id} carries {persons} passengers ({persons * PASSENGER_WEIGHT_KG:.0f} kg) "
                         f"at t={e.time_s}; limit {spec.max_persons} / {spec.max_weight_kg:.0f} kg")

    def _check_motion(self, spec, evs: list[Event]) -> None:
        stops = sorted({(e.time_s, e.floor) for e in evs})
        for (t1, f1), (t2, f2) in zip(stops, stops[1:]):
            if abs(t2 - t1) < 1e-9 and f1 != f2:
                self.add(6, None, f"{spec.id} at floors {f1} and {f2} at the same time t={t1}")
        # lower bounds between distinct stops; the car starts at initial_floor with doors closed at t=0
        prev_t, prev_f, doors_open = 0.0, spec.initial_floor, False
        for t, f in stops:
            if f == prev_f and doors_open:
                prev_t = t
                continue
            need = (spec.door_close_s if doors_open else 0.0) + spec.travel_time(prev_f, f) + spec.door_open_s
            if t - prev_t < need - self.tol:
                self.add(6, None, f"{spec.id} stop at floor {f} t={t}: only {t - prev_t:.2f} s after "
                                  f"floor {prev_f} t={prev_t}, needs at least {need:.2f} s")
            prev_t, prev_f, doors_open = t, f, True
