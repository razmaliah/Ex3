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
├── __main__.py          CLI: python -m simulator {generate,check,run,analyze}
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
```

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
    def floor_bottom_y(self, floor: float) -> float   # fractional floor = moving car
    def floor_top_y(self, floor: float) -> float
    def shaft_x(self, car_index: int) -> int
    def waiting_x(self, car_index: int) -> int

class SimulationView(SimulationObserver):
    def __init__(self, building: BuildingSpec, speed: float = 10.0, fps: int = 30, max_height: int = 900)
    def on_tick(self, sim: Simulation) -> None   # input, draw (at most fps), keep pace with `speed`
    def on_event(self, event: Event) -> None     # recent PICKUP / DROPOFF list in the footer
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
running average total time. The view only observes, so a run with `--gui` writes the same `output.csv`.
Library: **pygame-ce** (community edition, `import pygame`, same API), because classic pygame has no
ready-made builds for new Python versions. Tests use the SDL dummy video driver, so they run in CI without a screen.

### 3.2.11 CLI (`__main__.py`)

```
python -m simulator generate --config CFG [--out requests.csv] [--duration 3600] [--rate 6]
                             [--profile uniform|up_peak|down_peak|lunch|mixed]
                             [--lobby-share 0.8] [--parking-share 0.3] [--group-prob 0] [--max-group 4]
python -m simulator check    --config CFG --requests requests.csv --output output.csv
                             [--links links.csv] [--tolerance 0.1]          # exit code 1 on violations
python -m simulator run      --config CFG --requests requests.csv [--out output.csv] [--links L]
                             [--allocator 127.0.0.1:5555 | --allocator first-fit
                              | --launch "CMD" [--port 5555] --strategy marginal|nearest]
                             [--dt 0.1] [--max-time S] [--no-check]      # runs the checker at the end
                             [--gui] [--speed 10]                        # live pygame view
python -m simulator fake-allocator [--host 127.0.0.1] [--port 5555]      # Python FirstFit host over TCP
python -m simulator analyze  output.csv [more.csv ...] [--charts results/]   # uses <name>.links.csv if present
```

`generate`, `check`, `run`, `analyze` and `fake-allocator` are implemented. Errors in input files are printed and the exit code is 1.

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
├── CMakeLists.txt
├── third_party/ArduinoJson.h
├── core/
│   ├── include/alloc/   types.h motion.h car_model.h strategy.h allocator_core.h json_codec.h protocol_handler.h
│   └── src/             *.cpp
├── pc_host/main.cpp
├── esp32/               platformio.ini, src/main.cpp, include/secrets.example.h
└── tests/               doctest-based unit tests
```

### 3.3.1 `types.h`

```cpp
namespace alloc {
struct BoardingTime { double mean, std, min; };

struct ElevatorSpec {
    std::string id;
    std::vector<int> floors;          // expanded, sorted
    int initialFloor;
    double maxWeightKg; int maxPersons;
    double doorOpenS, doorCloseS, maxSpeed, acceleration;
    BoardingTime boarding;
    bool serves(int floor) const;
};

struct BuildingSpec { std::string name; std::vector<int> floors; std::vector<ElevatorSpec> elevators;
                      std::optional<int> lobbyFloor; };
struct SimulationConfig { long long seed; BuildingSpec building; };

struct Request  { std::string requestId; double timeS; int src, dst; };
struct Response { std::string requestId, elevatorId; };
struct ElevatorState { std::string elevatorId; double timeS; int floor; std::vector<int> queue;
                       std::optional<int> persons; std::optional<double> loadKg; };

constexpr double kPassengerWeightKg = 80.0;
}
```

### 3.3.2 `motion.h`

```cpp
double travelTime(double distanceFloors, double vMax, double accel);   // same formula as motion.py
double travelTime(const ElevatorSpec&, int from, int to);
```

### 3.3.3 `CarModel` – the allocator's picture of one car

```cpp
enum class PaxStatus { Waiting, Riding };
struct PlannedPax { std::string requestId; int src, dst; double requestTime; PaxStatus status; };

class CarModel {
public:
    explicit CarModel(const ElevatorSpec& spec);
    const ElevatorSpec& spec() const;
    int floor() const; int direction() const; double timeS() const;
    const std::vector<PlannedPax>& passengers() const;

    void applyState(const ElevatorState& s);          // correct the model (see below)
    void addPassenger(const Request& r);              // after the decision is final
    CarModel withPassenger(const Request& r) const;   // copy for "what if"

    std::vector<int> plannedStops() const;            // same rules as Python Car.queue() (3.1)
    double estimateCost(double now) const;            // Σ estimated remaining total time of its passengers
    double etaPickup(const std::string& requestId, double now) const;
    int    estimatedPersonsAt(int floor, int dir) const;   // for capacity check (§1.3)
    double estimatedLoadAt(int floor, int dir) const;
};
```

- `estimateCost` walks `plannedStops()` from the current floor and time, adding `travelTime` between stops and
  `doorOpenS + n·boarding.mean + doorCloseS` at each stop (the allocator uses the **mean**, it cannot know the real draws).
  For every passenger the estimated total time is `dropoffEta − requestTime`.
- `applyState` corrections: take `floor`, `timeS` and `persons`/`loadKg` from the report. A passenger whose `dst` is
  no longer reachable in `queue` after the car passed it is removed (delivered). A waiting passenger whose `src` stop
  disappeared while the car was there becomes `Riding`, unless `persons` shows the car was full (then they are
  removed: the simulator will send a re-request).

### 3.3.4 `Strategy`

```cpp
class Strategy {
public:
    virtual ~Strategy() = default;
    virtual std::string name() const = 0;
    // candidates: cars that serve src and dst; hasRoom[i] = capacity estimate allows one more
    virtual std::size_t choose(const Request& r, const std::vector<CarModel>& cars,
                               const std::vector<std::size_t>& candidates,
                               const std::vector<bool>& hasRoom, double now) const = 0;
};

class NearestCarStrategy   : public Strategy { ... };  // min |floor − src|, prefer idle / same direction
class MarginalCostStrategy : public Strategy { ... };  // min [cost(with r) − cost(without r)]  (§1.8)

std::unique_ptr<Strategy> makeStrategy(const std::string& name);   // "nearest" | "marginal"
```

### 3.3.5 `AllocatorCore`

```cpp
class AllocatorCore {
public:
    explicit AllocatorCore(std::unique_ptr<Strategy> strategy);
    void configure(const SimulationConfig& cfg);   // resets all cars to initialFloor, idle
    void onState(const ElevatorState& s);          // throws ProtocolError on unknown elevator id
    Response onRequest(const Request& r);          // final; updates the chosen CarModel
    const std::vector<CarModel>& cars() const;
private:
    std::vector<std::size_t> candidates(const Request& r) const;   // serve src and dst (§13.8)
    std::vector<bool> roomFlags(const Request& r, const std::vector<std::size_t>& c) const;
};
```

If no car has room, the strategy still chooses among all candidates (problem definition §1.3).

### 3.3.6 `json_codec.h`, `ProtocolHandler`

```cpp
struct ProtocolError : std::runtime_error { using runtime_error::runtime_error; };

SimulationConfig parseConfig(JsonObjectConst body);
Request          parseRequest(JsonObjectConst body);
ElevatorState    parseState(JsonObjectConst body);
std::string      encodeResponse(const Response&);     // {"type":"response","body":{...}}
std::string      encodeAck();                         // {"type":"ack"}
std::string      encodeError(const std::string& msg); // {"type":"error","body":{"message":...}}

class ProtocolHandler {
public:
    explicit ProtocolHandler(AllocatorCore& core);
    std::string handleLine(const std::string& line);  // never throws; returns one reply line (no '\n')
};
```

Unknown keys in a body are rejected (contract: no extra keys). Messages other than `config` before the first `config` → `error`.

### 3.3.7 Hosts

- **`pc_host`**: `allocator_host --port 5555 --strategy marginal`. Single TCP client at a time, reads lines, replies.
  Winsock on Windows, BSD sockets elsewhere (small `#ifdef` wrapper `socket_io.h`).
- **`esp32`**: `setup()` connects to WiFi (credentials in `include/secrets.h`, git-ignored; `secrets.example.h` committed),
  starts `WiFiServer(5555)`; `loop()` reads `\n`-terminated lines into `ProtocolHandler`. Strategy fixed at compile time.
  `JsonDocument` capacity sized for the largest expected config (checked on PC in a test).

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

**Tolerance:** `kTieToleranceS = 0.5` s (a starting value; may be tuned in experiments).
Smaller differences are below the noise of random boarding times and do not matter to a passenger.

**How to apply the tolerance** (avoids the non-transitive "a ≈ b, b ≈ c, but a ≉ c" trap):
1. compute the main score of every candidate and take the minimum `best`;
2. keep only candidates with `score ≤ best + kTieToleranceS`;
3. among them pick the minimum of the tuple `(etaPickup, assignedCount, configIndex)`, compared exactly.

For `NearestCar` the main score is an integer distance, so step 2 keeps only exact ties.

Cars without room (`hasRoom == false`) are considered only if no car has room (§3.3.5); the same rule then applies to them.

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
