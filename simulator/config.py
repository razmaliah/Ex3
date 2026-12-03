"""Load and validate a contract config file (CONTRACT.md §3–7, §13).

Validation runs in two stages:
1. JSON Schema (config/elevator-contract.schema.json) – types, required keys, no extra keys.
2. Contract rules the schema cannot express (§13 rules 1–5 and 7). All violations are
   collected and reported together, so a user fixes the file in one pass.
Rules 6 and 8 concern requests/responses and are checked in requests_io / allocator_client.
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

import jsonschema

from simulator.motion import travel_time as _travel_time

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCHEMA_PATH = REPO_ROOT / "config" / "elevator-contract.schema.json"


class ConfigError(ValueError):
    """The config file is missing, not JSON, or breaks the contract."""

    def __init__(self, errors: list[str] | str):
        self.errors = [errors] if isinstance(errors, str) else list(errors)
        super().__init__("Invalid config:\n" + "\n".join(f"  - {e}" for e in self.errors))


@dataclass(frozen=True)
class BoardingTime:
    mean: float
    std: float
    min: float

    def draw(self, rng: random.Random) -> float:
        """One passenger's boarding (or exit) time: max(min, N(mean, std²))."""
        return max(self.min, rng.gauss(self.mean, self.std))


@dataclass(frozen=True)
class ElevatorSpec:
    id: str
    floors: tuple[int, ...]          # expanded, sorted ascending
    initial_floor: int
    max_weight_kg: float
    max_persons: int
    door_open_s: float
    door_close_s: float
    max_speed: float                 # max_speed_floors_per_s
    acceleration: float              # acceleration_floors_per_s2
    boarding: BoardingTime

    def serves(self, floor: int) -> bool:
        return floor in self._floor_set

    def travel_time(self, from_floor: int, to_floor: int) -> float:
        return _travel_time(to_floor - from_floor, self.max_speed, self.acceleration)

    @cached_property
    def _floor_set(self) -> frozenset[int]:
        # cached_property writes to __dict__ directly, so it works on a frozen dataclass
        return frozenset(self.floors)


@dataclass(frozen=True)
class BuildingSpec:
    name: str
    floors: tuple[int, ...]
    elevators: tuple[ElevatorSpec, ...]
    address: str | None = None
    building_type: str | None = None
    lobby_floor: int | None = None
    occupants: int | None = None

    def elevator(self, elevator_id: str) -> ElevatorSpec:
        for e in self.elevators:
            if e.id == elevator_id:
                return e
        raise KeyError(f"unknown elevator id {elevator_id!r}")

    def can_serve(self, src: int, dst: int) -> bool:
        """True if at least one car stops at both floors (contract §13.6)."""
        return any(e.serves(src) and e.serves(dst) for e in self.elevators)


@dataclass(frozen=True)
class SimulationConfig:
    seed: int
    building: BuildingSpec
    raw: dict[str, Any]              # original JSON, sent unchanged to the allocator


def expand_floors(spec: dict | list) -> tuple[int, ...]:
    """Contract `Floors`: {"min": a, "max": b} or an explicit list → sorted tuple."""
    if isinstance(spec, dict):
        return tuple(range(spec["min"], spec["max"] + 1))
    return tuple(sorted(spec))


class ConfigLoader:
    def __init__(self, schema_path: Path = DEFAULT_SCHEMA_PATH):
        with open(schema_path, encoding="utf-8") as f:
            schema = json.load(f)
        self._validator = jsonschema.Draft202012Validator(schema)

    def load(self, path: Path | str) -> SimulationConfig:
        path = Path(path)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            raise ConfigError(f"file not found: {path}") from None
        except json.JSONDecodeError as e:
            raise ConfigError(f"{path} is not valid JSON: {e}") from None
        return self.from_dict(data)

    def from_dict(self, data: dict) -> SimulationConfig:
        self.validate_schema(data)
        self.validate_rules(data)
        return _build(data)

    def validate_schema(self, data: dict) -> None:
        errors = sorted(self._validator.iter_errors(data), key=lambda e: list(e.absolute_path))
        if errors:
            raise ConfigError([f"{_json_path(e.absolute_path)}: {e.message}" for e in errors])

    def validate_rules(self, data: dict) -> None:
        """Contract §13 rules 1–5 and 7. Assumes the schema already passed."""
        errors: list[str] = []
        b = data["building"]

        # rule 4 for the building range; an inverted range gives an empty floor set
        errors += _range_errors(b["floors"], "building.floors")
        building_floors = set(expand_floors(b["floors"]))

        seen_ids: set[str] = set()
        for i, e in enumerate(b["elevators"]):
            where = f"building.elevators[{i}] ({e['id']})"
            # rule 1: unique ids
            if e["id"] in seen_ids:
                errors.append(f"{where}: duplicate elevator id {e['id']!r}")
            seen_ids.add(e["id"])
            # rule 4: car range max >= min
            errors += _range_errors(e["floors"], f"{where}.floors")
            car_floors = set(expand_floors(e["floors"]))
            # rule 2: car floors ⊆ building floors
            outside = sorted(car_floors - building_floors)
            if outside:
                errors.append(f"{where}.floors: not in the building: {outside}")
            # rule 3: initial floor is one of the car's floors
            if e["initial_floor"] not in car_floors:
                errors.append(f"{where}.initial_floor {e['initial_floor']} is not served by this car")
            # rule 5: boarding min <= mean
            bt = e["boarding_time_s"]
            if bt["min"] > bt["mean"]:
                errors.append(f"{where}.boarding_time_s: min ({bt['min']}) > mean ({bt['mean']})")

        # rule 7: lobby floor exists
        lobby = b.get("metadata", {}).get("lobby_floor")
        if lobby is not None and lobby not in building_floors:
            errors.append(f"building.metadata.lobby_floor {lobby} is not a building floor")

        if errors:
            raise ConfigError(errors)


def _range_errors(spec: dict | list, where: str) -> list[str]:
    if isinstance(spec, dict) and spec["max"] < spec["min"]:
        return [f"{where}: max ({spec['max']}) < min ({spec['min']})"]
    return []


def _json_path(parts) -> str:
    out = "$"
    for p in parts:
        out += f"[{p}]" if isinstance(p, int) else f".{p}"
    return out


def _build(data: dict) -> SimulationConfig:
    b = data["building"]
    meta = b.get("metadata", {})
    elevators = tuple(
        ElevatorSpec(
            id=e["id"],
            floors=expand_floors(e["floors"]),
            initial_floor=e["initial_floor"],
            max_weight_kg=float(e["max_weight_kg"]),
            max_persons=e["max_persons"],
            door_open_s=float(e["door_open_s"]),
            door_close_s=float(e["door_close_s"]),
            max_speed=float(e["max_speed_floors_per_s"]),
            acceleration=float(e["acceleration_floors_per_s2"]),
            boarding=BoardingTime(**{k: float(v) for k, v in e["boarding_time_s"].items()}),
        )
        for e in b["elevators"]
    )
    building = BuildingSpec(
        name=b["name"],
        floors=expand_floors(b["floors"]),
        elevators=elevators,
        address=b.get("address"),
        building_type=meta.get("building_type"),
        lobby_floor=meta.get("lobby_floor"),
        occupants=meta.get("occupants"),
    )
    return SimulationConfig(seed=data["seed"], building=building, raw=data)
