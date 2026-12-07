"""GUI tests run without a screen (SDL dummy video driver), also in CI."""
import json
import os
import random

os.environ["SDL_VIDEODRIVER"] = "dummy"      # must be set before pygame opens a display

import pytest

pygame = pytest.importorskip("pygame")

from simulator.__main__ import main  # noqa: E402
from simulator.allocator_client import FirstFitAllocator  # noqa: E402
from simulator.car import Car, CarPhase, Passenger  # noqa: E402
from simulator.config import REPO_ROOT, ConfigLoader  # noqa: E402
from simulator.events import EventKind  # noqa: E402
from simulator.generator import RequestGenerator, TrafficParams  # noqa: E402
from simulator.gui import Layout, SimulationView  # noqa: E402
from simulator.output import OutputWriter  # noqa: E402
from simulator.requests_io import Request, write_requests_csv  # noqa: E402
from simulator.simulation import Simulation  # noqa: E402

EXAMPLE = REPO_ROOT / "config" / "example.config.json"


@pytest.fixture
def config():
    return ConfigLoader().load(EXAMPLE)


@pytest.fixture
def requests(config):
    return RequestGenerator(config, TrafficParams(duration_s=120, rate_per_min=10)).generate()


@pytest.fixture
def view(config):
    v = SimulationView(config.building, speed=0)
    yield v
    v.close()


# ---------- pure geometry ----------

def test_layout_geometry(config):
    L = Layout(config.building, max_height=900)
    floors = list(config.building.floors)
    ys = [L.floor_bottom_y(f) for f in floors]
    assert all(a > b for a, b in zip(ys, ys[1:]))                   # higher floor = higher on screen
    assert L.floor_bottom_y(floors[0] + 0.5) == pytest.approx((ys[0] + ys[1]) / 2)   # moving car in between
    assert 16 <= L.floor_h <= 40 and L.height <= 900
    shafts = [L.shaft_x(i) for i in range(len(config.building.elevators))]
    assert shafts[1] - shafts[0] >= L.SHAFT_W + L.WAIT_W                # no overlap
    assert shafts[-1] + L.SHAFT_W + L.GAP <= L.panel_x                  # side panel right of the shafts
    assert L.panel_x + L.PANEL_W <= L.width - L.MARGIN
    assert L.floor_top_y(floors[-1]) >= L.HEADER


def test_low_building_still_fits_the_side_panel(config):
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    raw["building"]["floors"] = {"min": 0, "max": 3}
    raw["building"]["metadata"]["lobby_floor"] = 0
    raw["building"]["elevators"] = [dict(raw["building"]["elevators"][0], floors={"min": 0, "max": 3})]
    L = Layout(ConfigLoader().from_dict(raw).building)
    needed = (3 * (L.LINE_H + 12) + (L.ASSIGN_LINES + 1 + 1 + L.LEGEND_LINES) * L.LINE_H)
    assert L.height - L.HEADER - L.FOOTER >= needed


def test_tall_building_floors_stay_readable(config):
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    raw["building"]["floors"] = {"min": 0, "max": 80}
    raw["building"]["elevators"] = [dict(raw["building"]["elevators"][0], floors={"min": 0, "max": 80})]
    L = Layout(ConfigLoader().from_dict(raw).building, max_height=900)
    assert L.floor_h == 16                    # minimum height; the window grows instead of squeezing floors


def test_doors_open_fraction(config):
    spec = config.building.elevators[0]       # door_open 2.0, door_close 2.5
    car = Car(spec, random.Random(0))
    assert car.doors_open_fraction(0) == 0.0
    car.assign(Passenger("R1", "R1", spec.initial_floor, 5, 0.0, 0.0))
    car.step(0.0, 0.1)                        # passenger is on this floor: doors start opening at 0
    assert car.phase is CarPhase.DOORS_OPENING
    assert car.doors_open_fraction(1.0) == pytest.approx(0.5)
    car.step(0.1, 2.0)                        # fully open at t = 2, transfer
    assert car.doors_open_fraction(2.1) == 1.0


# ---------- the view observes a run ----------

def test_gui_does_not_change_the_run(config, requests, view):
    plain, shown = OutputWriter(), OutputWriter()
    Simulation(config, requests, FirstFitAllocator(), plain).run()
    result = Simulation(config, requests, FirstFitAllocator(), shown, observer=view).run()
    assert result.completed
    assert [e.to_row() for e in shown.events] == [e.to_row() for e in plain.events]


def test_closing_the_window_stops_the_run(config, requests, view):
    pygame.event.post(pygame.event.Event(pygame.QUIT))
    result = Simulation(config, requests, FirstFitAllocator(), OutputWriter(), observer=view).run()
    assert view.closed and not result.completed
    assert result.end_time == pytest.approx(0.1)          # stopped after the first tick


def test_assignments_are_listed_newest_last(config, view):
    sim = Simulation(config, [Request(0.0, "R1", 0, 12), Request(0.0, "R2", 15, 10)], FirstFitAllocator(),
                     OutputWriter(), observer=view)
    sim.step()
    assert [(e.request_id, e.elevator_id) for e in view._assigned] == [("R1", "E1"), ("R2", "E1")]
    assert all(e.kind is EventKind.ASSIGN for e in view._assigned)
    assert not view._recent                                # PICKUP / DROPOFF go to the footer list


def test_speed_keys(config):
    v = SimulationView(config.building, speed=8)
    try:
        for key in (pygame.K_UP, pygame.K_UP, pygame.K_DOWN):
            pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key))
        v._handle_input(None)
        assert v.speed == 16
    finally:
        v.close()


def test_screenshot(config, view, tmp_path):
    sim = Simulation(config, [Request(0.0, "R1", 0, 12), Request(0.0, "R2", 15, 10), Request(0.5, "R3", 3, 0)],
                     FirstFitAllocator(), OutputWriter(), observer=view)
    for _ in range(40):                                  # mid-run: cars moving, doors, waiting passengers
        sim.step()
    view.save_screenshot(sim, tmp_path / "gui.png")
    assert (tmp_path / "gui.png").read_bytes()[:4] == b"\x89PNG"


def test_cli_run_with_gui(tmp_path, capsys, requests):
    write_requests_csv(tmp_path / "requests.csv", requests)
    code = main(["run", "--config", str(EXAMPLE), "--requests", str(tmp_path / "requests.csv"),
                 "--out", str(tmp_path / "output.csv"), "--allocator", "first-fit", "--gui", "--speed", "0"])
    assert code == 0 and "OK" in capsys.readouterr().out


def test_allocator_label_for_each_way_of_running():
    from argparse import Namespace
    from simulator.__main__ import _allocator_label
    assert _allocator_label(Namespace(launch="host.exe", strategy="nearest", allocator=None)) == "NearestCar (C++ host)"
    assert _allocator_label(Namespace(launch="host.exe", strategy="marginal", allocator=None)) ==         "MarginalCost (C++ host)"
    assert _allocator_label(Namespace(launch=None, strategy="marginal", allocator="first-fit")) ==         "first-fit (Python fake)"
    assert _allocator_label(Namespace(launch=None, strategy="marginal", allocator="10.0.0.7:5555")) ==         "allocator at 10.0.0.7:5555"
