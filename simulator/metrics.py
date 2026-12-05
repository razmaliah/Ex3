"""Metrics of a run, computed from output.csv (+ links.csv) only (low-level design §3.2.9).

Per passenger (contract §"metrics", problem definition §1.6), counted from the passenger's FIRST request:
    wait  = PICKUP − ASSIGN(first request)
    ride  = DROPOFF − PICKUP
    total = DROPOFF − ASSIGN(first request)          ← the objective
A passenger who did not fit and re-requested ("R12-2") is one passenger; the wait includes the time spent
waiting for the second car. Because only contract files are read, other teams' outputs can be measured too.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

from simulator.events import Event, EventKind, read_links_csv, read_output_csv


@dataclass(frozen=True)
class PassengerTimes:
    original_id: str
    wait: float
    ride: float
    total: float
    rerequests: int                  # 0 = boarded the first car assigned


@dataclass(frozen=True)
class Metrics:
    n: int                           # delivered passengers
    n_undelivered: int               # passengers with no DROPOFF (e.g. run stopped by --max-time)
    avg_total: float
    avg_wait: float
    max_wait: float
    avg_ride: float
    p95_total: float
    max_total: float
    n_full_car: int                  # passengers who had to re-request at least once
    stops_per_car: dict[str, int]


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..100): a value that really occurred, no interpolation."""
    if not values:
        return math.nan
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


class MetricsAnalyzer:
    def __init__(self, output_path: Path | str, links_path: Path | str | None = None):
        events = read_output_csv(output_path)
        links = read_links_csv(links_path) if links_path is not None else {}
        self._init(events, links)

    @classmethod
    def from_events(cls, events: list[Event], links: dict[str, str] | None = None) -> "MetricsAnalyzer":
        self = cls.__new__(cls)
        self._init(events, links or {})
        return self

    def _init(self, events: list[Event], links: dict[str, str]) -> None:
        self.events = events
        self.links = links
        self._times: list[PassengerTimes] | None = None
        self._undelivered = 0

    # ---------- public ----------

    def passenger_times(self) -> list[PassengerTimes]:
        """One entry per delivered passenger, in order of first request."""
        if self._times is None:
            self._times = self._compute_times()
        return self._times

    def metrics(self) -> Metrics:
        times = self.passenger_times()
        totals = [p.total for p in times]
        waits = [p.wait for p in times]
        return Metrics(
            n=len(times),
            n_undelivered=self._undelivered,
            avg_total=_mean(totals),
            avg_wait=_mean(waits),
            max_wait=max(waits, default=math.nan),
            avg_ride=_mean([p.ride for p in times]),
            p95_total=percentile(totals, 95),
            max_total=max(totals, default=math.nan),
            n_full_car=sum(p.rerequests > 0 for p in times),
            stops_per_car=self._stops_per_car(),
        )

    @staticmethod
    def compare(runs: dict[str, "MetricsAnalyzer"]) -> list[dict]:
        """One flat row per run (stops summed over cars), ready to print or write as CSV."""
        rows = []
        for name, analyzer in runs.items():
            row = asdict(analyzer.metrics())
            row["stops"] = sum(row.pop("stops_per_car").values())
            rows.append({"run": name, **row})
        return rows

    # ---------- internals ----------

    def _compute_times(self) -> list[PassengerTimes]:
        first_of = lambda rid: self.links.get(rid, rid)                     # noqa: E731
        assign: dict[str, float] = {}             # original id -> ASSIGN time of the first request
        chain_len: dict[str, int] = defaultdict(int)
        pickup: dict[str, float] = {}             # request id -> PICKUP time
        dropoff: dict[str, tuple[str, float]] = {}  # original id -> (request id that arrived, time)
        for e in self.events:
            orig = first_of(e.request_id)
            if e.kind is EventKind.ASSIGN:
                chain_len[orig] += 1
                if e.request_id == orig:
                    assign[orig] = e.time_s
            elif e.kind is EventKind.PICKUP:
                pickup[e.request_id] = e.time_s
            else:
                dropoff[orig] = (e.request_id, e.time_s)

        times = []
        for orig, t_assign in sorted(assign.items(), key=lambda kv: (kv[1], kv[0])):
            if orig not in dropoff:
                self._undelivered += 1
                continue
            rid, t_drop = dropoff[orig]
            t_pick = pickup[rid]
            times.append(PassengerTimes(orig, t_pick - t_assign, t_drop - t_pick, t_drop - t_assign,
                                        chain_len[orig] - 1))
        return times

    def _stops_per_car(self) -> dict[str, int]:
        stops: dict[str, set] = defaultdict(set)
        for e in self.events:
            if e.kind is not EventKind.ASSIGN:
                stops[e.elevator_id].add((round(e.time_s, 2), e.floor))
        return {car: len(s) for car, s in sorted(stops.items())}


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else math.nan
