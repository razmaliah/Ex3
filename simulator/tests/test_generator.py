import dataclasses

import pytest

from simulator.__main__ import main
from simulator.config import REPO_ROOT, ConfigLoader
from simulator.generator import RequestGenerator, TrafficParams, TrafficProfile
from simulator.requests_io import read_requests_csv, validate_requests

EXAMPLE = REPO_ROOT / "config" / "example.config.json"


@pytest.fixture(scope="module")
def config():
    return ConfigLoader().load(EXAMPLE)


def _gen(config, **kw):
    params = TrafficParams(**{"duration_s": 3600, "rate_per_min": 30, **kw})
    return RequestGenerator(config, params).generate()


# ---------- general properties (any profile) ----------

def test_output_is_valid_and_sorted(config):
    reqs = _gen(config)
    validate_requests(reqs, config.building)          # sorted, unique, src≠dst, servable
    assert all(0 < r.time_s < 3600 for r in reqs)


def test_count_matches_rate(config):
    n = len(_gen(config, rate_per_min=30))            # expected 1800
    assert 1650 < n < 1950


def test_same_seed_same_requests(config):
    assert _gen(config) == _gen(config)


def test_other_seed_other_requests(config):
    other = dataclasses.replace(config, seed=config.seed + 1)
    assert _gen(config) != _gen(other)


def test_groups_share_time_and_floors(config):
    # low rate so that two separate arrivals never share a rounded timestamp
    reqs = _gen(config, rate_per_min=2, group_prob=1.0, max_group_size=3)
    by_time = {}
    for r in reqs:
        by_time.setdefault(r.time_s, set()).add((r.src, r.dst))
    sizes = [sum(1 for r in reqs if r.time_s == t) for t in by_time]
    assert all(2 <= s <= 3 for s in sizes)
    assert all(len(pairs) == 1 for pairs in by_time.values())


def test_respects_car_floors(config):
    # remove E1 → only E2 is left, serving 0 and 10..20
    b = config.building
    only_e2 = dataclasses.replace(config, building=dataclasses.replace(b, elevators=(b.elevator("E2"),)))
    reqs = _gen(only_e2, rate_per_min=10)
    assert all(r.src in (0, *range(10, 21)) and r.dst in (0, *range(10, 21)) for r in reqs)


@pytest.mark.parametrize("bad", [
    {"duration_s": 0}, {"rate_per_min": -1}, {"lobby_share": 1.5}, {"parking_share": 2},
    {"group_prob": -0.1}, {"max_group_size": 1},
])
def test_invalid_params(bad):
    with pytest.raises(ValueError):
        TrafficParams(**{"duration_s": 10, "rate_per_min": 1, **bad})


def test_cli_writes_a_valid_file(tmp_path, config):
    out = tmp_path / "requests.csv"
    assert main(["generate", "--config", str(EXAMPLE), "--out", str(out), "--duration", "600"]) == 0
    assert read_requests_csv(out, config.building)


# ---------- peak profiles (need _pick_up_peak) ----------

ENTRANCES = {0, -1, -2}       # example config: lobby 0 + parking -1, -2
WORK = set(range(1, 21))


def _entrance_fraction(reqs, field):
    return sum(getattr(r, field) in ENTRANCES for r in reqs) / len(reqs)


def test_entrances_are_lobby_and_parking(config):
    params = TrafficParams(duration_s=10, rate_per_min=1)
    assert sorted(RequestGenerator(config, params).entrances) == [-2, -1, 0]


def test_up_peak_starts_mostly_at_entrances(config):
    reqs = _gen(config, profile=TrafficProfile.UP_PEAK, lobby_share=0.8)
    assert _entrance_fraction(reqs, "src") == pytest.approx(0.8, abs=0.05)


def test_up_peak_full_share_goes_entrance_to_work_floor(config):
    reqs = _gen(config, profile=TrafficProfile.UP_PEAK, lobby_share=1.0)
    assert all(r.src in ENTRANCES and r.dst in WORK for r in reqs)


def test_parking_share_splits_lobby_and_parking(config):
    reqs = _gen(config, profile=TrafficProfile.UP_PEAK, lobby_share=1.0, parking_share=0.3)
    share = lambda f: sum(r.src == f for r in reqs) / len(reqs)
    assert share(0) == pytest.approx(0.7, abs=0.05)
    # the 30% via parking is split equally between -1 and -2, going straight up
    assert share(-1) == pytest.approx(0.15, abs=0.04)
    assert share(-2) == pytest.approx(0.15, abs=0.04)


def test_zero_parking_share_uses_only_lobby(config):
    reqs = _gen(config, profile=TrafficProfile.UP_PEAK, lobby_share=1.0, parking_share=0.0)
    assert all(r.src == 0 for r in reqs)


def test_building_without_parking_uses_lobby(config):
    b = config.building
    no_parking = dataclasses.replace(config, building=dataclasses.replace(b, floors=tuple(range(0, 21))))
    reqs = _gen(no_parking, profile=TrafficProfile.UP_PEAK, lobby_share=1.0, parking_share=0.9)
    assert all(r.src == 0 for r in reqs)


def test_up_peak_inside_trips_avoid_entrances(config):
    reqs = _gen(config, profile=TrafficProfile.UP_PEAK, lobby_share=0.0)
    assert all(r.src in WORK and r.dst in WORK for r in reqs)


def test_down_peak_ends_mostly_at_entrances(config):
    reqs = _gen(config, profile=TrafficProfile.DOWN_PEAK, lobby_share=0.8)
    assert _entrance_fraction(reqs, "dst") == pytest.approx(0.8, abs=0.05)


def test_mixed_changes_over_the_day(config):
    reqs = _gen(config, profile=TrafficProfile.MIXED, lobby_share=0.9)
    morning = [r for r in reqs if r.time_s < 1200]
    evening = [r for r in reqs if r.time_s >= 2400]
    assert _entrance_fraction(morning, "src") > 0.8
    assert _entrance_fraction(evening, "dst") > 0.8
