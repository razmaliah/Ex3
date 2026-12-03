import copy
import json
import random

import pytest

from simulator.config import (
    REPO_ROOT,
    BoardingTime,
    ConfigError,
    ConfigLoader,
    expand_floors,
)

EXAMPLE = REPO_ROOT / "config" / "example.config.json"


@pytest.fixture(scope="module")
def loader():
    return ConfigLoader()


@pytest.fixture
def data():
    with open(EXAMPLE, encoding="utf-8") as f:
        return json.load(f)


# ---------- happy path ----------

def test_example_config_loads(loader):
    cfg = loader.load(EXAMPLE)
    b = cfg.building
    assert cfg.seed == 42
    assert b.floors == tuple(range(-2, 21))
    assert b.lobby_floor == 0
    assert [e.id for e in b.elevators] == ["E1", "E2"]
    e2 = b.elevator("E2")
    assert e2.floors == (0, *range(10, 21))
    assert e2.serves(15) and not e2.serves(5)
    assert e2.boarding == BoardingTime(mean=1.0, std=0.2, min=0.3)


def test_raw_is_the_original_json(loader, data):
    assert loader.from_dict(data).raw == data


def test_can_serve(loader):
    b = loader.load(EXAMPLE).building
    assert b.can_serve(-2, 15)          # E1 serves everything
    assert b.can_serve(0, 20)


def test_unknown_elevator_id(loader):
    with pytest.raises(KeyError):
        loader.load(EXAMPLE).building.elevator("E9")


def test_travel_time_uses_car_parameters(loader):
    e1 = loader.load(EXAMPLE).building.elevator("E1")
    assert e1.travel_time(0, 10) == pytest.approx(10 / 0.8 + 0.8 / 0.3)
    assert e1.travel_time(4, 4) == 0


def test_expand_floors():
    assert expand_floors({"min": -1, "max": 2}) == (-1, 0, 1, 2)
    assert expand_floors([12, 0, 10]) == (0, 10, 12)


# ---------- file errors ----------

def test_missing_file(loader, tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        loader.load(tmp_path / "nope.json")


def test_not_json(loader, tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{ not json", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid JSON"):
        loader.load(p)


# ---------- schema errors ----------

def test_extra_key_rejected(loader, data):
    data["building"]["elevators"][0]["color"] = "red"
    with pytest.raises(ConfigError, match="color"):
        loader.from_dict(data)


def test_missing_required_key(loader, data):
    del data["seed"]
    with pytest.raises(ConfigError, match="seed"):
        loader.from_dict(data)


def test_non_positive_speed(loader, data):
    data["building"]["elevators"][0]["max_speed_floors_per_s"] = 0
    with pytest.raises(ConfigError):
        loader.from_dict(data)


# ---------- contract §13 rules ----------

def _rule_errors(loader, data):
    with pytest.raises(ConfigError) as exc:
        loader.from_dict(data)
    return exc.value.errors


def test_rule1_duplicate_ids(loader, data):
    data["building"]["elevators"][1]["id"] = "E1"
    assert any("duplicate" in e for e in _rule_errors(loader, data))


def test_rule2_car_floor_outside_building(loader, data):
    data["building"]["elevators"][1]["floors"] = [0, 25]
    assert any("not in the building" in e and "25" in e for e in _rule_errors(loader, data))


def test_rule3_initial_floor_not_served(loader, data):
    data["building"]["elevators"][1]["initial_floor"] = 5      # E2 skips 1–9
    assert any("initial_floor" in e for e in _rule_errors(loader, data))


def test_rule4_inverted_range(loader, data):
    data["building"]["elevators"][0]["floors"] = {"min": 5, "max": 1}
    assert any("max (1) < min (5)" in e for e in _rule_errors(loader, data))


def test_rule5_boarding_min_above_mean(loader, data):
    data["building"]["elevators"][0]["boarding_time_s"]["min"] = 2.0
    assert any("boarding_time_s" in e for e in _rule_errors(loader, data))


def test_rule7_lobby_not_in_building(loader, data):
    data["building"]["metadata"]["lobby_floor"] = 99
    assert any("lobby_floor" in e for e in _rule_errors(loader, data))


def test_all_rule_errors_reported_together(loader, data):
    data["building"]["elevators"][1]["id"] = "E1"
    data["building"]["metadata"]["lobby_floor"] = 99
    assert len(_rule_errors(loader, data)) == 2


def test_input_dict_not_modified(loader, data):
    before = copy.deepcopy(data)
    loader.from_dict(data)
    assert data == before


# ---------- boarding time draws ----------

def test_boarding_draw_without_noise():
    assert BoardingTime(1.2, 0.0, 0.3).draw(random.Random(1)) == 1.2


def test_boarding_draw_never_below_min():
    bt = BoardingTime(mean=0.5, std=5.0, min=0.3)
    rng = random.Random(7)
    assert min(bt.draw(rng) for _ in range(1000)) >= 0.3


def test_boarding_draw_is_reproducible():
    bt = BoardingTime(1.2, 0.3, 0.3)
    a = [bt.draw(random.Random(42)) for _ in range(3)]
    b = [bt.draw(random.Random(42)) for _ in range(3)]
    assert a == b
