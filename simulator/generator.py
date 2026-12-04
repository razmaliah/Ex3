"""Time-based request generator (assignment step 7, low-level design §3.2.3).

Arrivals are a Poisson process (exponential gaps) with `rate_per_min` on average.
Each arrival picks (src, dst) according to the traffic profile and may be a group
of identical requests (contract §9: a group of k people = k requests).
Traffic parameters are our own generator inputs, not part of the contract config.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from enum import Enum

from simulator.config import SimulationConfig
from simulator.requests_io import TIME_DECIMALS, Request

_MAX_DRAWS = 1000


class TrafficProfile(Enum):
    UNIFORM = "uniform"        # any floor to any floor
    UP_PEAK = "up_peak"        # morning: most trips start at an entrance (lobby / parking)
    DOWN_PEAK = "down_peak"    # evening: most trips end at an entrance (mirror of UP_PEAK)
    LUNCH = "lunch"            # half up-peak trips, half down-peak trips
    MIXED = "mixed"            # a day: up-peak → lunch → down-peak, one third of the duration each


@dataclass(frozen=True)
class TrafficParams:
    duration_s: float
    rate_per_min: float
    profile: TrafficProfile = TrafficProfile.UNIFORM
    lobby_share: float = 0.8         # peak profiles: fraction of trips from/to an entrance
    parking_share: float = 0.3       # of those entrance trips: fraction using the parking floors
    group_prob: float = 0.0          # chance that an arrival is a group
    max_group_size: int = 4          # group size is uniform in [2, max_group_size]

    def __post_init__(self):
        if self.duration_s <= 0:
            raise ValueError("duration_s must be > 0")
        if self.rate_per_min <= 0:
            raise ValueError("rate_per_min must be > 0")
        if not 0 <= self.lobby_share <= 1:
            raise ValueError("lobby_share must be in [0, 1]")
        if not 0 <= self.parking_share <= 1:
            raise ValueError("parking_share must be in [0, 1]")
        if not 0 <= self.group_prob <= 1:
            raise ValueError("group_prob must be in [0, 1]")
        if self.max_group_size < 2:
            raise ValueError("max_group_size must be >= 2")


class RequestGenerator:
    def __init__(self, config: SimulationConfig, params: TrafficParams):
        self._building = config.building
        self._params = params
        self._rng = random.Random(config.seed)          # generator-only stream (decisions doc)
        floors = self._building.floors
        if len(floors) < 2:
            raise ValueError("the building needs at least 2 floors")
        self._lobby = self._building.lobby_floor
        if self._lobby is None:                         # fall back: lowest floor >= 0, else lowest
            self._lobby = min((f for f in floors if f >= 0), default=floors[0])
        self._floors = list(floors)
        # Entrances: the lobby and the parking floors below it. People arriving from outside
        # start at one of them and go straight to their floor (no stop at the lobby on the way).
        self._entrances = [f for f in floors if f <= self._lobby]
        self._parking = [f for f in floors if f < self._lobby]
        # Work floors: everything above the lobby (or all other floors if the lobby is the top).
        self._work_floors = [f for f in floors if f > self._lobby] or \
                            [f for f in floors if f != self._lobby]

    @property
    def lobby(self) -> int:
        return self._lobby

    @property
    def entrances(self) -> list[int]:
        return list(self._entrances)

    def generate(self) -> list[Request]:
        """Sorted requests R1..Rn with time_s < duration_s, every one servable by some car."""
        p = self._params
        rate_per_s = p.rate_per_min / 60.0
        trips: list[tuple[float, int, int]] = []
        t = 0.0
        while True:
            t += self._rng.expovariate(rate_per_s)
            if t >= p.duration_s:
                break
            src, dst = self._draw_servable_trip(t)
            size = 1
            if p.group_prob and self._rng.random() < p.group_prob:
                size = self._rng.randint(2, p.max_group_size)
            trips += [(round(t, TIME_DECIMALS), src, dst)] * size
        requests = [Request(time_s=tm, request_id=f"R{i}", src=s, dst=d)
                    for i, (tm, s, d) in enumerate(trips, start=1)]
        return sorted(requests)

    # ---------- trip choice ----------

    def _draw_servable_trip(self, t: float) -> tuple[int, int]:
        for _ in range(_MAX_DRAWS):
            src, dst = self._pick_src_dst(t)
            if src != dst and self._building.can_serve(src, dst):
                return src, dst
        raise RuntimeError("could not draw a servable trip; check the elevators' floors")

    def _profile_at(self, t: float) -> TrafficProfile:
        if self._params.profile is not TrafficProfile.MIXED:
            return self._params.profile
        third = self._params.duration_s / 3
        if t < third:
            return TrafficProfile.UP_PEAK
        if t < 2 * third:
            return TrafficProfile.LUNCH
        return TrafficProfile.DOWN_PEAK

    def _pick_src_dst(self, t: float) -> tuple[int, int]:
        profile = self._profile_at(t)
        if profile is TrafficProfile.UNIFORM:
            src, dst = self._rng.sample(self._floors, 2)
            return src, dst
        if profile is TrafficProfile.UP_PEAK:
            return self._pick_up_peak()
        if profile is TrafficProfile.DOWN_PEAK:
            src, dst = self._pick_up_peak()
            return dst, src                              # evening = morning reversed
        # LUNCH: half going out (down-peak), half coming back (up-peak)
        src, dst = self._pick_up_peak()
        return (src, dst) if self._rng.random() < 0.5 else (dst, src)

    def _pick_up_peak(self) -> tuple[int, int]:
        """One morning trip (src, dst). Team decision (Shirel), see docs/00_decisions.md.

        - With probability lobby_share: someone arrives from outside and goes to a work floor
          (all equally likely). They start at a parking floor with probability parking_share
          (parking floors equally likely; straight up, no stop at the lobby), otherwise at the lobby.
          A fixed parking_share keeps the lobby share independent of how many parking floors exist.
        - Otherwise: someone already inside moves between two different work floors.
        DOWN_PEAK and LUNCH reuse this method by reversing the trip.
        """
        if self._rng.random() < self._params.lobby_share or len(self._work_floors) < 2:
            return self._pick_entrance(), self._rng.choice(self._work_floors)
        src, dst = self._rng.sample(self._work_floors, 2)
        return src, dst

    def _pick_entrance(self) -> int:
        if self._parking and self._rng.random() < self._params.parking_share:
            return self._rng.choice(self._parking)
        return self._lobby
