# 3. Low-Level Design

Detailed classes, public methods and parameters for every component of `docs/02_high_level_design.md`.
Names and units follow `CONTRACT.md`. Team rules the contract leaves open are in `docs/00_decisions.md`.

Conventions:
- Python: package `simulator/`, Python 3.11+, type hints, `@dataclass(frozen=True)` for value objects. Private members start with `_`.
- C++: C++17, namespace `alloc`, headers in `allocator/core/include/alloc/`. No exceptions cross the protocol boundary; errors become `error` messages.
- Time is always `float`/`double` seconds of **simulation time**. Floors are `int`.

---

## 3.1 Shared behaviour rules (both sides must implement them identically)

The allocator only answers *which car*. The **order of stops** is decided by the car itself, and the allocator must
predict it to estimate costs. So the simulator (`Car`) and the allocator (`CarModel`) implement the **same** rules:

**R1 – Stop calls.** Each assigned passenger creates two calls on their car:
- a *pickup call* `(src, dir)` where `dir = sign(dst − src)` (the car stops at `src` for this passenger only when it will continue in `dir`, or is idle there);
- a *drop-off call* `(dst)` that becomes active when the passenger is on board.

**R2 – Collective control.** A moving car keeps its direction `d` while it has an active call ahead in `d`
(drop-off ahead, or pickup ahead with any direction). It stops at:
- every floor with a drop-off call, and
- every floor with a pickup call whose `dir == d`.

When no call is left ahead, it reverses (if a call exists behind) or becomes idle.
At the turning point it also serves pickup calls with the opposite direction on that floor.

**R3 – Idle car.** An idle car with a new call moves towards it. An idle car stays where it is (no parking moves, for now).

**R4 – Stop sequence.** At a stop: doors open (`door_open_s`) → passengers exit one by one → passengers enter one by one
(each takes one `boarding_time_s` draw) → doors close (`door_close_s`) → move.
`PICKUP` and `DROPOFF` are stamped at the moment the doors are fully open (contract §12).

**R5 – Capacity.** A waiting passenger enters only if after entering `persons ≤ max_persons` and `load ≤ max_weight_kg`
(80 kg per passenger). Otherwise they stay, and when the car leaves the simulator creates a re-request (see 3.2.6).

**R6 – Order of processing.** Requests with equal `time_s` are processed by `request_id` (contract §11),
compared as a plain string (`R10 < R2`; see "Sort order of requests" in `docs/00_decisions.md`).
Cars are always iterated in config order.

**R7 – Committed target.** A moving car does not change its target. It stops at the floor it set off for,
and new calls (even on the way) are planned from there. `ElevatorState.queue[0]` of a moving car is that target,
so the allocator's dry run must start with it.

### 3.1.1 Exact algorithm (reference: `simulator/stop_rules.py`)

The words above leave small choices open; this is the precise version both sides implement.
Shared cases: `tests/shared/stop_order_cases.json` (the C++ `plannedStops()` must pass all of them).

`next_stop(pos, d, drops, waiting, at_rest)` → (floor, arrival direction) or none:
1. **Idle** (`d = 0`): a pickup at `pos` → stop at `pos`, arrival direction 0.
   Else head for the **nearest** call floor (**tie → the upper floor**) and continue with that direction.
2. **Direction `d`**: the nearest floor **ahead** with a drop-off, or with a pickup whose dir = `d`
   (at rest, a dir = `d` pickup at `pos` itself counts as ahead). If none, but pickups with dir = −`d` exist
   ahead, go to the **farthest** of them (turning point).
3. Nothing ahead: reverse and apply 2 with −`d`.

`departure_dir(f, arrival_dir, drops_after_exits, waiting)` at a stop; only pickups at `f` with this
direction board here:
- arrived moving (`d ≠ 0`): keep `d` if a dir = `d` pickup waits at `f` or any call is ahead in `d`;
  else −`d` if a dir = −`d` pickup waits at `f`; else 0.
- arrived from idle (`d = 0`): up if an up pickup waits at `f`, else down if a down pickup waits, else 0.

---

## 3.2 PC side (Python package `simulator/`)

```
simulator/
├── __init__.py
├── __main__.py          CLI: python -m simulator {generate,check,run,analyze,experiment,fake-allocator}
├── config.py            config dataclasses + ConfigLoader                      (implemented)
├── requests_io.py       Request + requests.csv read/write/validate              (implemented)
├── generator.py         RequestGenerator                                       (implemented)
├── motion.py            pure motion math (trapezoidal profile)                 (implemented)
├── events.py            Event, EventKind + output.csv / links.csv read/write   (implemented)
├── checker.py           invariant checker for any run (testing strategy §4.5)  (implemented)
├── stop_rules.py        next_stop / departure_dir / planned_stops (§3.1.1)     (implemented)
├── car.py               Car, Passenger, CarPhase                               (implemented)
├── simulation.py        Simulation (engine)                                     (implemented)
├── allocator_client.py  AllocatorClient, TcpAllocatorClient, FirstFitAllocator  (implemented)
├── fake_allocator_host.py  Python stand-in for the C++ host (FirstFit over TCP) (implemented)
├── output.py            OutputWriter                                            (implemented)
├── metrics.py           MetricsAnalyzer                                         (implemented)
├── charts.py            matplotlib charts                                       (implemented)
├── experiments.py       paired experiment runner (testing strategy §4.9)        (implemented)
├── gui.py               pygame live view (Layout + SimulationView)                (implemented)
├── palette.py           colors shared by charts and GUI                          (implemented)
└── tests/
```

### 3.2.1 `config.py`

```python
@dataclass(frozen=True)
class BoardingTime:
    mean: float
    std: float
    min: float
    def draw(self, rng: random.Random) -> float          # max(min, gauss(mean, std))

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
    def serves(self, floor: int) -> bool
    def travel_time(self, from_floor: int, to_floor: int) -> float   # uses motion.travel_time

@dataclass(frozen=True)
class BuildingSpec:
    name: str
    floors: tuple[int, ...]
    elevators: tuple[ElevatorSpec, ...]
    address: str | None = None
    building_type: str | None = None
    lobby_floor: int | None = None
    occupants: int | None = None
    def elevator(self, elevator_id: str) -> ElevatorSpec
    def can_serve(self, src: int, dst: int) -> bool       # some car serves both

@dataclass(frozen=True)
class SimulationConfig:
    seed: int
    building: BuildingSpec
    raw: dict                        # the original JSON, sent unchanged to the allocator

class ConfigError(ValueError): ...

class ConfigLoader:
    def __init__(self, schema_path: Path = DEFAULT_SCHEMA_PATH)
    def load(self, path: Path) -> SimulationConfig      # read + validate + build
    def from_dict(self, data: dict) -> SimulationConfig
    def validate_schema(self, data: dict) -> None       # jsonschema, raises ConfigError
    def validate_rules(self, data: dict) -> None        # contract §13 rules 1–5, 7
def expand_floors(spec: dict | list) -> tuple[int, ...]
```

Rule §13.6 (`src ≠ dst`, servable) is checked in `requests_io`; rule §13.8 in `AllocatorClient`.

### 3.2.2 `requests_io.py`

```python
@dataclass(frozen=True, order=True)
class Request:
    time_s: float                    # first field → natural sort by (time_s, request_id)
    request_id: str                  # compared as a plain string (decisions doc)
    src: int
    dst: int
    def to_message(self) -> dict     # contract Request object (keys in contract order)

class RequestsError(ValueError):     # all problems collected; message shows the first 20
    errors: list[str]

HEADER = ["request_id", "time_s", "src", "dst"]
TIME_DECIMALS = 2
def read_requests_csv(path: Path | str, building: BuildingSpec | None = None) -> list[Request]
def write_requests_csv(path: Path | str, requests: Iterable[Request]) -> None   # sorts, 2 decimals
def validate_requests(requests: list[Request], building: BuildingSpec | None = None) -> None
```

`validate_requests` checks: non-empty and unique `request_id`, `time_s ≥ 0`, `src ≠ dst`, sorted by
`(time_s, request_id)` (contract §11) and, when `building` is given, that some car serves both floors (§13.6).
`read_requests_csv` also requires the exact header and 4 columns per row.

### 3.2.3 `generator.py`

```python
class TrafficProfile(Enum):
    UNIFORM = "uniform"        # any floor to any other floor
    UP_PEAK = "up_peak"        # morning: most trips start at an entrance (lobby / parking)
    DOWN_PEAK = "down_peak"    # evening: up_peak trips reversed
    LUNCH = "lunch"            # half up_peak trips, half down_peak trips
    MIXED = "mixed"            # up_peak → lunch → down_peak, one third of the duration each

@dataclass(frozen=True)
class TrafficParams:               # __post_init__ validates ranges, raises ValueError
    duration_s: float                # > 0
    rate_per_min: float              # > 0, average arrivals (Poisson process)
    profile: TrafficProfile = TrafficProfile.UNIFORM
    lobby_share: float = 0.8         # [0,1] peak profiles: fraction of trips from/to an entrance
    parking_share: float = 0.3       # [0,1] of those entrance trips: fraction starting at a parking floor
    group_prob: float = 0.0          # [0,1] chance that an arrival is a group (k identical requests)
    max_group_size: int = 4          # >= 2, group size is uniform in [2, max_group_size]

class RequestGenerator:
    def __init__(self, config: SimulationConfig, params: TrafficParams)   # ValueError if < 2 floors
    lobby: int                       # property: lobby_floor or the fallback below
    entrances: list[int]             # property: the lobby and every floor below it (parking)
    def generate(self) -> list[Request]       # sorted, ids R1..Rn, time_s < duration_s, all servable
    # private: _draw_servable_trip(t), _profile_at(t), _pick_src_dst(t), _pick_up_peak(), _pick_entrance()
```

- RNG: `random.Random(config.seed)`, used only by the generator (the simulator has its own stream, 3.2.6).
- If `lobby_floor` is missing, the lowest floor ≥ 0 is used (or the lowest floor if all are negative).
- **Work floors** = every floor above the lobby (if the lobby is the top floor: every other floor).
- Traffic model (details in `docs/00_decisions.md`): with probability `lobby_share` a trip goes from an entrance
  to a work floor (from a parking floor with probability `parking_share`, otherwise from the lobby), else between
  two work floors. `down_peak` / `lunch` reuse this by reversing the trip.
- Times are rounded to `TIME_DECIMALS`; all members of a group get the same time and floors, consecutive ids.
- Pairs no car can serve are redrawn, up to 1000 times, then `RuntimeError` (contract §13.6).

### 3.2.4 `motion.py` (pure functions, mirrored in C++ `motion.h`)

```python
def travel_time(distance: float, v_max: float, accel: float) -> float      # §1.2 of problem definition
def position_at(t: float, start: float, end: float, v_max: float, accel: float) -> float  # for the GUI
```

### 3.2.5 `car.py`

```python
class CarPhase(Enum):
    IDLE, MOVING, DOORS_OPENING, TRANSFER, DOORS_CLOSING

@dataclass
class Passenger:
    request_id: str                  # current request id (changes on re-request)
    original_id: str                 # first request id (metrics)
    src: int
    dst: int
    request_time: float
    first_request_time: float
    weight_kg: float = 80.0
    pickup_time: float | None = None
    dropoff_time: float | None = None

class Car:
    def __init__(self, spec: ElevatorSpec, rng: random.Random)
    # read-only state
    id: str; floor: int; position: float; direction: int; phase: CarPhase
    riders: list[Passenger]; waiting: list[Passenger]
    persons: int; load_kg: float
    # commands
    def assign(self, passenger: Passenger) -> None        # adds pickup call (R1)
    def step(self, now: float, dt: float) -> list[Event]  # advance by dt, return PICKUP/DROPOFF events
    # queries
    def queue(self) -> list[int]                          # planned stop floors in order (R2)
    def to_state(self, now: float) -> dict                # contract ElevatorState
    def just_stopped(self) -> bool                        # doors finished opening in the last step
    def left_behind(self) -> list[Passenger]              # passengers who did not fit, cleared on read
```

### 3.2.6 `simulation.py`

```python
@dataclass
class SimulationResult:
    passengers: list[Passenger]
    rerequest_links: dict[str, str]   # new request_id -> original request_id
    end_time: float
    completed: bool                   # False if stopped by max_time_s before everyone arrived

class SimulationObserver(Protocol):
    def on_tick(self, sim: "Simulation") -> None
    def on_event(self, event: Event) -> None

class Simulation:
    def __init__(self, config: SimulationConfig, requests: list[Request],
                 allocator: AllocatorClient, output: OutputWriter,
                 dt: float = 0.1, max_time_s: float | None = None,
                 observer: SimulationObserver | None = None)
    now: float
    cars: list[Car]
    def run(self) -> SimulationResult     # until every passenger is delivered (or max_time_s)
    def step(self) -> None                # one tick: dispatch due requests → move cars → handle stops
    def is_done(self) -> bool
```

One tick (`step`):
1. For each request with `time_s ≤ now` (in order, R6): send `state` for every car, send `request`,
   check the answer (car exists, serves `src` and `dst`), `car.assign(...)`, write `ASSIGN`.
2. `car.step(now, dt)` for every car; write returned events.
3. For every car that just stopped: send its `state`.
4. For every passenger left behind by a departing car: create a re-request `"<original_id>-<n>"` (n = 2, 3, …)
   at `now` and push it to the pending queue; record the link.
5. `now += dt`.

Details: the clock is `tick × dt` (no float drift); the allocator gets `config` once, at the first tick; a
re-request's `time_s` is the end of the tick in which the doors closed. Without an observer (no GUI), ticks where
all cars are idle and the next request is later are skipped — same result, much faster.

The simulator RNG is `random.Random(seed)`; each car gets `random.Random(seed * 1000 + car_index)` so that boarding
draws of one car do not depend on the others.

### 3.2.7 `allocator_client.py`

```python
class AllocatorError(RuntimeError): ...

class AllocatorClient(ABC):
    @abstractmethod
    def configure(self, raw_config: dict) -> None
    @abstractmethod
    def report_state(self, state: dict) -> None
    @abstractmethod
    def request(self, request: Request) -> str        # returns elevator_id
    def close(self) -> None

class TcpAllocatorClient(AllocatorClient):
    def __init__(self, host: str = "127.0.0.1", port: int = 5555, timeout_s: float = 5.0,
                 validate: bool = False, connect_timeout_s: float | None = None)
    @classmethod
    def launch_local(cls, command: Sequence[str] | Path | str, port: int = 5555, strategy: str = "marginal",
                     startup_timeout_s: float = 10.0, **kwargs) -> "TcpAllocatorClient"
        # runs `<command> --port P --strategy S` and connects (retrying while it starts); close() stops it
    # private: _send(type, body) -> dict  (one line out, one line in; raises on "error")

class FirstFitAllocator(AllocatorClient):
    """In-process fake for tests: first car (config order) that serves src and dst."""
```

### 3.2.8 `events.py`, `output.py`

```python
# events.py (implemented)
class EventKind(str, Enum): ASSIGN = "ASSIGN"; PICKUP = "PICKUP"; DROPOFF = "DROPOFF"

@dataclass(frozen=True)
class Event:
    request_id: str; time_s: float; src: int; dst: int
    elevator_id: str; kind: EventKind; floor: int
    def to_row(self) -> list[str]                  # output.csv row, time with 2 decimals

class OutputError(ValueError): ...                 # missing file, wrong header, bad row

OUTPUT_HEADER = ["request_id", "time_s", "src", "dst", "elevator_id", "event", "floor"]
LINKS_HEADER  = ["request_id", "original_request_id"]
def write_output_csv(path: Path | str, events: list[Event]) -> None
def read_output_csv(path: Path | str) -> list[Event]
def write_links_csv(path: Path | str, links: dict[str, str]) -> None   # new id -> original id
def read_links_csv(path: Path | str) -> dict[str, str]

# output.py (implemented): collects the events of a run, writes them sorted on close()
class OutputWriter:
    def __init__(self, path: Path | None = None, links_path: Path | None = None)   # None = memory only
    def write(self, event: Event) -> None
    def write_link(self, new_id: str, original_id: str) -> None   # links file: request_id,original_request_id
    def close(self) -> None        # also usable as a context manager
```

`output.csv` rows are written in event-time order; equal times keep the order they were produced. The writer buffers
and sorts (stable) because an `ASSIGN` carries the request time, while the request is only dispatched at the next tick,
after the cars already produced events up to that tick.

### 3.2.9 `metrics.py`, `charts.py`

```python
@dataclass(frozen=True)
class PassengerTimes:
    original_id: str; wait: float; ride: float; total: float; rerequests: int

@dataclass(frozen=True)
class Metrics:
    n: int; n_undelivered: int
    avg_total: float; avg_wait: float; max_wait: float
    avg_ride: float; p95_total: float; max_total: float; n_full_car: int
    stops_per_car: dict[str, int]

class MetricsAnalyzer:
    def __init__(self, output_path: Path, links_path: Path | None = None)
    @classmethod
    def from_events(cls, events: list[Event], links: dict[str, str] | None = None) -> "MetricsAnalyzer"
    def passenger_times(self) -> list[PassengerTimes]      # delivered passengers only
    def metrics(self) -> Metrics
    @staticmethod
    def compare(runs: dict[str, "MetricsAnalyzer"]) -> list[dict]   # one flat row per run, no pandas
def percentile(values: list[float], q: float) -> float     # nearest rank

# charts.py (matplotlib Figure API, no pyplot): PNGs for the report
def plot_total_time_hist(runs: dict[str, MetricsAnalyzer], out: Path) -> None   # outline per run + mean
def plot_comparison_bars(runs: dict[str, MetricsAnalyzer], out: Path) -> None   # avg wait + avg ride per run
def plot_experiment_grid(summary: list[dict], out: Path, metric: str = "avg_total") -> None
    # one panel per profile, low/medium/high on x, a bar per strategy, error bar = std over seeds
def plot_improvement(gains: list[dict], out: Path, method: str = "marginal", baseline: str = "nearest") -> None
    # one horizontal bar per scenario: % lower average total time, error bar = std of the paired gain
```

**`experiments.py`** (implemented) runs the §4.9 plan from `config/experiments.json`:

```python
@dataclass(frozen=True)
class Scenario:          # name, profile, rate_per_min, lobby_share=0.8, parking_share=0.3, group_prob=0.0
@dataclass(frozen=True)
class ExperimentPlan:    # duration_s, seeds, strategies, scenarios
    @classmethod
    def load(cls, path) -> "ExperimentPlan"       # the "grid" (profiles x rates) expands to "<profile>-<level>"
    def quick(self) -> "ExperimentPlan"           # 2 seeds, <= 600 s, medium load only
@dataclass(frozen=True)
class RunRow:            # scenario, profile, rate_per_min, seed, strategy, n, avg_total, avg_wait, avg_ride,
                         # p95_total, max_wait, n_full_car, stops, violations
def run_plan(plan, raw_config: dict, make_allocator: Callable[[str], AllocatorClient],
             out_dir, progress=print) -> list[RunRow]
def summarize(rows) -> list[dict]                 # mean and sample std per (scenario, strategy)
def paired_improvement(rows, baseline="nearest", method="marginal") -> list[dict]
def write_outputs(rows, out_dir) -> None          # runs.csv, summary.csv, summary.md
def read_runs_csv(path) -> list[RunRow]
```

The runs are **paired**: requests are generated once per (scenario, seed) and every strategy gets the same ones,
so the difference per seed comes only from the allocator. `make_allocator(strategy)` is called once per
strategy; `configure` resets it between runs (one host process per strategy, not per run). Every run is checked
with the invariant checker (§4.5) and its violation count is a column in `runs.csv`. Per-run files go to
`<out>/runs/<scenario>/seed<k>/` and are not committed (`.gitignore`); only the summaries and charts are.

`metrics.py` and `charts.py` are implemented. Times are counted from the passenger's **first** request (re-requests
followed through `links.csv`): `wait = PICKUP − first ASSIGN`, `ride = DROPOFF − PICKUP`, `total = wait + ride`.
Passengers without a `DROPOFF` are not in the averages; they are counted in `n_undelivered`.
`stops_per_car` counts distinct `(time, floor)` of `PICKUP`/`DROPOFF` rows (a car only stops for passengers).
Run colors in charts follow a fixed categorical order, so a run keeps its color across charts.

### 3.2.10 `gui.py`

```python
class Layout:                                   # pure geometry, testable without a window
    def __init__(self, building: BuildingSpec, max_height: int = 900)
    floor_h: int; width: int; height: int        # floor height clamped to 16..40 px
    panel_x: int                                 # left edge of the side panel (right of the shafts)
    def floor_bottom_y(self, floor: float) -> float   # fractional floor = moving car
    def floor_top_y(self, floor: float) -> float
    def shaft_x(self, car_index: int) -> int
    def waiting_x(self, car_index: int) -> int

class SimulationView(SimulationObserver):
    def __init__(self, building: BuildingSpec, speed: float = 10.0, fps: int = 30, max_height: int = 900,
                 allocator: str = "")           # e.g. "MarginalCost (C++ host)", shown in the header and title
    def on_tick(self, sim: Simulation) -> None   # input, draw (at most fps), keep pace with `speed`
    def on_event(self, event: Event) -> None     # ASSIGN -> side panel; PICKUP / DROPOFF -> footer
    def should_stop(self) -> bool                # window closed / Esc
    def save_screenshot(self, sim, path) -> None
    def close(self) -> None
```

`speed` = simulation seconds per wall second (`0` = as fast as possible). Keys: space = pause, ↑/↓ = speed ×2/÷2,
Esc or closing the window = stop: `Simulation.run()` asks the observer's optional `should_stop()` after every tick and
returns with `completed = False`; the outputs written so far are kept and the checker is skipped.
Drawn: one shaft per car (floors it does not serve are shaded), the car at its exact position with sliding doors
(`Car.doors_open_fraction(now)`), a dot at its committed target (R7), load `persons/max` beside the shaft,
passengers waiting **for that car** per floor (count + ▲/▼), header with clock, delivered, riding, waiting and the
running average total time. A **side panel** shows the allocation: the last 10 assignments
(time, request, `src → dst`, the chosen car in its color), every car's planned stops (`Car.queue()`, next stop
first, with its direction), and a legend of the symbols. The view only observes, so a run with `--gui` writes the
same `output.csv`.
Library: **pygame-ce** (community edition, `import pygame`, same API), because classic pygame has no
ready-made builds for new Python versions. Tests use the SDL dummy video driver, so they run in CI without a screen.

### 3.2.11 CLI (`__main__.py`)

Files are written into missing folders too: `write_requests_csv`, `write_output_csv` and `write_links_csv`
create the parent folder first (e.g. `results/` on a fresh checkout).


```
python -m simulator generate --config CFG [--out requests.csv] [--duration 3600] [--rate 6]
                             [--profile uniform|up_peak|down_peak|lunch|mixed]
                             [--lobby-share 0.8] [--parking-share 0.3] [--group-prob 0] [--max-group 4]
python -m simulator check    --config CFG --requests requests.csv --output output.csv
                             [--links links.csv] [--tolerance 0.1]          # exit code 1 on violations
                             # without --links: <output>.links.csv is used if it exists
python -m simulator run      --config CFG --requests requests.csv [--out output.csv] [--links L]
                             [--allocator 127.0.0.1:5555 | --allocator first-fit
                              | --launch "CMD" [--port 5555] --strategy marginal|nearest]
                             [--dt 0.1] [--max-time S] [--no-check]      # runs the checker at the end
                             [--gui] [--speed 10]                        # live pygame view
python -m simulator fake-allocator [--host 127.0.0.1] [--port 5555]      # Python FirstFit host over TCP
python -m simulator analyze  output.csv [more.csv ...] [--charts results/]   # uses <name>.links.csv if present
python -m simulator experiment --config CFG [--plan config/experiments.json] [--out results/experiments]
                             (--launch "CMD" | --allocator first-fit) [--quick]   # §4.9, exit code 1 on violations
```

`generate`, `check`, `run`, `analyze`, `experiment` and `fake-allocator` are implemented. Errors in input files are printed and the exit code is 1.

### 3.2.12 `checker.py` (implemented)

```python
@dataclass(frozen=True)
class Violation:
    rule: int; request_id: str | None; message: str

@dataclass
class CheckReport:
    passengers: int
    violations: list[Violation]
    ok: bool                                      # property: no violations
    def rules_broken(self) -> set[int]
    def summary(self, max_lines: int = 30) -> str

def check_run(config: SimulationConfig, requests: list[Request], events: list[Event],
              links: dict[str, str] | None = None, tolerance_s: float = 0.1) -> CheckReport
```

Checks the 7 rules of testing strategy §4.5 on any run: one `ASSIGN` per request; consistent `PICKUP`/`DROPOFF`
(same car, right floors, right order); the car serves both floors; every passenger delivered exactly once
(following re-request links); capacity never exceeded (exits before entries at equal times); stops physically
reachable (`door_close + travel_time + door_open`, minus `tolerance_s` for the time step); rows sorted by time.
It depends only on contract files, so it can check other teams' outputs too.

---

## 3.3 Allocator side (C++, `allocator/`)

```
allocator/
├── CMakeLists.txt         alloc_core (static lib), allocator_host, allocator_tests       (implemented)
├── third_party/           ArduinoJson.h (with one local patch), doctest.h, README.md    (implemented)
├── core/
│   ├── include/alloc/     types.h motion.h stop_rules.h car_model.h strategy.h
│   │                      allocator_core.h json_codec.h protocol_handler.h               (implemented)
│   └── src/               *.cpp                                                          (implemented)
├── pc_host/main.cpp       TCP host                                                       (implemented)
├── esp32/                 platformio.ini, src/main.cpp, include/secrets.example.h        (implemented)
└── tests/                 doctest unit tests + the shared cases of tests/shared/         (implemented)
```

Build (any C++17 compiler + CMake ≥ 3.16):

```
cmake -S allocator -B allocator/build -DCMAKE_BUILD_TYPE=Release
cmake --build allocator/build
ctest --test-dir allocator/build --output-on-failure
```

### 3.3.1 `types.h` (implemented)

```cpp
namespace alloc {
struct BoardingTime { double mean, std, min; };

struct ElevatorSpec {
    std::string id;
    std::vector<int> floors;          // expanded, sorted, unique
    int initialFloor;
    double maxWeightKg; int maxPersons;
    double doorOpenS, doorCloseS, maxSpeed, acceleration;
    BoardingTime boarding;
    bool serves(int floor) const;
};

struct BuildingSpec { std::string name; std::vector<int> floors; std::vector<ElevatorSpec> elevators;
                      std::optional<int> lobbyFloor; };
struct SimulationConfig { std::int64_t seed; BuildingSpec building; };

struct Request  { std::string requestId; double timeS; int src, dst; };
struct Response { std::string requestId, elevatorId; };
struct ElevatorState { std::string elevatorId; double timeS; int floor; std::vector<int> queue;
                       std::optional<int> persons; std::optional<double> loadKg; };

struct ProtocolError : std::runtime_error { ... };   // becomes an "error" reply
constexpr double kPassengerWeightKg = 80.0;
int sign(double x);
}
```

### 3.3.2 `motion.h` (implemented)

```cpp
double travelTime(double distanceFloors, double vMax, double accel);   // same formula as motion.py
double travelTime(const ElevatorSpec&, int from, int to);
```

Checked against `tests/shared/motion_cases.json` (also read by the Python tests) within `1e-9`.

### 3.3.3 `stop_rules.h` (implemented)

A line-by-line port of `simulator/stop_rules.py` (§3.1.1), with the same names:

```cpp
struct Call { int src, dst; int dir() const; };
struct NextStop { int floor; int arrivalDir; };

std::optional<NextStop> nextStop(int pos, int d, const std::vector<int>& drops,
                                 const std::vector<Call>& waiting, bool atRest = true);
int departureDir(int f, int arrivalDir, const std::vector<int>& drops, const std::vector<Call>& waiting);
std::vector<int> plannedStops(int floor, int direction, std::vector<int> drops, std::vector<Call> waiting,
                              std::optional<int> target = {}, std::optional<int> arrivalDir = {});
```

`drops` keep boarding order and `waiting` keeps assignment order, as in the Python `Car` (the order matters in one
rare case of `departureDir`). Checked against `tests/shared/stop_order_cases.json`.

### 3.3.4 `CarModel` – the allocator's picture of one car (implemented)

```cpp
struct PlannedPax { std::string requestId; int src, dst; double requestTime; int dir() const; };

struct DryRun {                                   // allocation method §5.3
    std::vector<int> stops;
    std::map<std::string, double> pickupEta, dropoffEta;   // doors fully open at src / dst
    std::map<std::string, int> personsAtPickup;            // persons on board right after boarding
    double cost;                                           // Σ (dropoffEta − requestTime)
};

class CarModel {
public:
    explicit CarModel(const ElevatorSpec& spec);    // at initialFloor, idle, empty, time 0
    const ElevatorSpec& spec() const;
    int floor() const;                              // last reported floor
    int direction() const; std::optional<int> target() const; double timeS() const;
    const std::vector<PlannedPax>& riding() const;  // boarding order
    const std::vector<PlannedPax>& waiting() const; // assignment order
    int assignedCount() const; bool idle() const;
    std::optional<int> reportedPersons() const; std::optional<double> reportedLoadKg() const;
    int reconcileMisses() const;                    // reports the model could not explain (diagnostics)

    void applyState(const ElevatorState& s);        // correct the model (below)
    void addPassenger(const Request& r);            // after the decision is final
    CarModel withPassenger(const Request& r) const; // copy for "what if"
    void placeAtRest(int floor, int direction, double readyTimeS);   // tests / shared cases
    void addRiding(const PlannedPax&); void addWaiting(const PlannedPax&);

    std::vector<int> plannedStops() const;          // same as the simulator's Car.queue()
    DryRun dryRun(double now) const;
    double estimateCost(double now) const;          // dryRun(now).cost
};
```

**State.** Besides the passengers, the model keeps what the simulator's `Car` uses to decide: the floor it stands at
(or left from), its direction, the committed target (R7) with the arrival direction, and two estimated times:
`readyTime` (doors closed, the car may leave) and `departTime` (it left towards the target).

**Dry run.** As in §5.3 of the allocation method, with the mean boarding time. A committed car arrives at its target
at `max(now, departTime + travelTime)`; a car at rest leaves at `max(now, readyTime)`. The dry run applies no capacity
limit (everyone fits); `personsAtPickup` is what the room check uses. Checked against `tests/shared/cost_cases.json`,
which the Python tests replay on the real simulator `Car`.

**Tracking (`applyState`).** A report says only `floor`, `queue` and (optionally) `persons` / `load_kg`, so the model
explains it by replaying what the real car could have done since the last report, with the rules of §3.1:

| Transition | Meaning |
|---|---|
| `depart(k)` | the car commits to its next stop (R7), deciding as if the newest `k` assigned passengers were not there yet (`k = 0..3`): it may have left just before they were assigned |
| `arrive` | it reaches the target: riders for that floor leave, waiting passengers for the departure direction board in assignment order as long as they fit (R5); the others are dropped from the model, because the simulator will send them as new requests |
| `redecide` | it had not left after all, and decided again with all calls |

Breadth first, up to 4 transitions; the first resulting state whose `plannedStops()` equals the reported `queue`,
whose floor fits the reported `floor`, and whose number of riders equals `persons` (when reported) is adopted.
If none fits, the check of `persons` is dropped; if still none fits, the model is rebuilt from the report alone
(riders whose `dst` left the queue are delivered, waiting passengers whose `src` left it are on board) and
`reconcileMisses()` grows. Finally, a car at rest with calls whose estimated `readyTime` has passed is committed to
its next stop, because the real car has left by then.
With our simulator every stop is reported, so the explanation is exact: in all end-to-end runs so far,
`reconcileMisses() == 0` (the PC host prints the total when the simulator disconnects).

### 3.3.5 `Strategy` (implemented)

A strategy only gives a candidate car its main score (lower is better). Eligibility, the room filter and the
tie-break are shared (`chooseCar`), so the two strategies are compared fairly.

```cpp
struct Candidate {                 // what the core computed for one car that serves src and dst
    std::size_t index;             // config order
    const CarModel* car;
    DryRun without, with;          // dry runs without / with the new passenger
    bool hasRoom;                  // capacity at the moment of pickup (§3.3.6)
    double etaPickup;              // of the new passenger, from `with`
};

class Strategy {
public:
    virtual ~Strategy() = default;
    virtual std::string name() const = 0;
    virtual double score(const Request& r, const Candidate& c) const = 0;
};
class NearestCarStrategy   : public Strategy { ... };  // floors to reach src in the passenger's direction (§5.6)
class MarginalCostStrategy : public Strategy { ... };  // with.cost − without.cost (§5.4)

std::unique_ptr<Strategy> makeStrategy(const std::string& name);   // "nearest" | "marginal"
```

### 3.3.6 `AllocatorCore` (implemented)

```cpp
constexpr double kTieToleranceS = 0.5;

Candidate evaluateCar(const CarModel& car, std::size_t index, const Request& r);
std::size_t chooseCar(const Strategy& s, const Request& r, const std::vector<Candidate>& candidates);  // §3.4

class AllocatorCore {
public:
    explicit AllocatorCore(std::unique_ptr<Strategy> strategy);
    void configure(const SimulationConfig& cfg);   // resets all cars to initialFloor, idle, empty
    bool configured() const;
    void onState(const ElevatorState& s);          // ProtocolError on an unknown elevator id
    Response onRequest(const Request& r);          // final; adds r to the chosen CarModel
    std::vector<Candidate> evaluate(const Request& r) const;   // cars that serve src and dst (contract §13.8)
    const std::vector<CarModel>& cars() const;
    const Strategy& strategy() const;
};
```

- `onRequest` throws `ProtocolError` if `src == dst` or no car serves both floors (contract §13.6).
- **Room** (`hasRoom`): `personsAtPickup ≤ max_persons` and `personsAtPickup · 80 kg ≤ max_weight_kg`. If the sensors
  report more persons or kg than the model's riders, the extra is added (it is assumed to still be on board).
  If no car has room, `chooseCar` chooses among all candidates (problem definition §1.3).

### 3.3.7 `json_codec.h`, `ProtocolHandler` (implemented)

```cpp
SimulationConfig parseConfig(JsonVariantConst body);
Request          parseRequest(JsonVariantConst body);
ElevatorState    parseState(JsonVariantConst body);
std::string      encodeResponse(const Response&);     // {"type":"response","body":{...}}
std::string      encodeAck();                         // {"type":"ack"}
std::string      encodeError(const std::string& msg); // {"type":"error","body":{"message":...}}

class ProtocolHandler {
public:
    explicit ProtocolHandler(AllocatorCore& core);
    std::string handleLine(const std::string& line);  // never throws; returns one reply line (no '\n')
};
```

Parsing is as strict as the schema: required keys, types (an integer field rejects `0.5`, a number field rejects a
string), ranges, no extra keys, plus the contract §13 rules 1–5 and 7. Messages other than `config` before the first
`config` → `error`. The replies match the Python reference `simulator/fake_allocator_host.py`.
ArduinoJson is patched to parse every decimal as `double` (see `allocator/third_party/README.md`).

### 3.3.8 Hosts

- **`pc_host`** (implemented): `allocator_host [--port 5555] [--strategy marginal|nearest] [--bind 127.0.0.1]`.
  One TCP client at a time, each with a fresh core; reads lines, replies to each. Winsock on Windows, BSD sockets
  elsewhere (`#ifdef` in `main.cpp`). On disconnect it prints the number of unexplained state reports to stderr.
- **`esp32`** (implemented; board: Waveshare ESP32-C6-Zero, see decisions "Hardware"): the board counterpart of
  `pc_host`. `setup()` starts WiFi (credentials in `include/secrets.h`, git-ignored; `secrets.example.h` committed)
  with modem sleep off. `loop()` starts `WiFiServer(5555)` once WiFi is connected (also when it comes up late) and
  serves one client at a time with a fresh `AllocatorCore`: `\n`-terminated lines go to `ProtocolHandler`, each
  reply is sent with **one** `write` (TCP no-delay). Serial (USB CDC) prints the IP (`READY <ip>:5555`), free heap
  after each `config` and after each client, and the unexplained state reports. Strategy fixed at compile time:
  PlatformIO envs `marginal` and `nearest`. The build takes `../core/src` directly (`src_dir = ..`), so the board
  compiles exactly the PC's core. ArduinoJson v7 allocates as needed (no fixed `JsonDocument` capacity); the
  largest config we use fits easily (results in `results/esp32/summary.md`).

---

## 3.4 Tie-breaking and edge cases in car choice

When several candidate cars have (almost) the same main score, the choice is made **lexicographically**:
each criterion is used only if all previous ones are tied.

| Order | Criterion | Why |
|---|---|---|
| 1 | Main score: marginal cost (`MarginalCost`) or distance (`NearestCar`) | the strategy itself |
| 2 | Earlier estimated pickup time of the new passenger (`etaPickup`) | directly part of the total time we minimize |
| 3 | Fewer passengers assigned to the car (waiting + riding) | spreads load, helps future passengers |
| 4 | Earlier in config order | always decides → deterministic, reproducible runs |

**Tolerance:** `kTieToleranceS = 0.5` s (checked against 0 and 2 s in the experiments, see
`results/experiments/tie_tolerance.md`; the results barely change, so 0.5 s stays).
Smaller differences are below the noise of random boarding times and do not matter to a passenger.

**How to apply the tolerance** (avoids the non-transitive "a ≈ b, b ≈ c, but a ≉ c" trap):
1. compute the main score of every candidate and take the minimum `best`;
2. keep only candidates with `score ≤ best + kTieToleranceS`;
3. among them pick the minimum of the tuple `(etaPickup, assignedCount, configIndex)`, compared exactly.

For `NearestCar` the main score is an integer distance, so step 2 keeps only exact ties.

Cars without room (`hasRoom == false`) are considered only if no car has room (§3.3.6); the same rule then applies to them.

---

## 3.5 Class diagram (main relations)

```mermaid
classDiagram
    direction LR
    class Simulation { +run() +step() +is_done() }
    class Car { +assign() +step() +queue() +to_state() }
    class AllocatorClient { <<abstract>> +configure() +report_state() +request() }
    class TcpAllocatorClient
    class FirstFitAllocator
    class OutputWriter { +write() +write_link() }
    class SimulationView { +on_tick() +on_event() }
    Simulation "1" *-- "many" Car
    Simulation --> AllocatorClient
    Simulation --> OutputWriter
    Simulation ..> SimulationView : observer
    AllocatorClient <|-- TcpAllocatorClient
    AllocatorClient <|-- FirstFitAllocator

    class ProtocolHandler { +handleLine() }
    class AllocatorCore { +configure() +onState() +onRequest() }
    class CarModel { +applyState() +withPassenger() +estimateCost() }
    class Strategy { <<abstract>> +choose() }
    ProtocolHandler --> AllocatorCore
    AllocatorCore "1" *-- "many" CarModel
    AllocatorCore --> Strategy
    Strategy <|-- NearestCarStrategy
    Strategy <|-- MarginalCostStrategy
    TcpAllocatorClient ..> ProtocolHandler : TCP JSON lines
```
