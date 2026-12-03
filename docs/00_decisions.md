# 0. Team Decisions

Decisions agreed by the team (Raz and Shirel). Update this file whenever a decision changes.

## Shared contract
- `CONTRACT.md` (repo root) is the class contract, **approved by the lecturer**. Do not change it.
- Machine-readable copies: `config/elevator-contract.schema.json` (JSON Schema) and `config/example.config.json`.
- All data between components (config, `Request`, `Response`, `ElevatorState`, `requests.csv`, `output.csv`) follows the contract exactly. No extra keys.

## Technology
| Part | Choice |
|---|---|
| Simulator, request generator, GUI, analysis | Python |
| Allocation algorithm | C++ |
| GUI | pygame (animation) + matplotlib (result charts). Simple, not fancy |
| Simulator ↔ algorithm communication | WiFi-style: TCP socket, one JSON message per line, message bodies as defined in the contract |
| Documentation language | English |

## Hardware
- We have no ESP32 board and probably won't get one, but the design must be ready for it.
- Therefore the C++ allocation core is **plain portable C++** (no Arduino/ESP headers), with two thin wrappers:
  - **PC host**: a local program the simulator connects to over TCP (stands in for the ESP32).
  - **ESP32 firmware**: the same core behind a WiFi TCP server (written, compiles, not tested on real hardware).
- The simulator does not know which of the two it is talking to.

## Protocol and timing (details in docs/02_high_level_design.md)
- Messages are wrapped as `{"type": ..., "body": <contract object>}`, one JSON per line, lock-step (send, wait for reply).
- The simulation runs in **simulation time** (not wall clock), with a fixed time step `dt`.
- The allocator offers two strategies: `NearestCar` (baseline) and `MarginalCost` (our method).

## Simulation rules not fixed by the contract
- **When `ElevatorState` is sent**: at every stop of every elevator, and for all elevators right before every `Request`.
- **Weight capacity**: assume an average passenger weighs **80 kg**. An elevator is a candidate only if it has room for one more passenger by both `max_persons` and `max_weight_kg` (remaining ≥ 80 kg). The allocator estimates the load *at the moment of pickup* from its internal model, not only the current `load_kg`.
- **Full elevator**: the allocator should avoid assigning a car that will be full, but it can still happen (as in real life).
  When a car arrives full, the passenger stays and, per the contract, sends a new `Request` (new `request_id`) when that car leaves.
  In `output.csv` the original request then has only an `ASSIGN` row. The simulator keeps its own link between the
  two requests, and our metrics count the passenger's total time from their **first** request.
- **Request generator parameters**: the contract config describes only the building and seed. Traffic parameters
  (duration, arrival rate, traffic profile) are generator inputs of our own (CLI args / separate file), not added to the contract.

## Request generator traffic model
- Arrivals: Poisson process (exponential gaps) with `rate_per_min`; a group of k people = k requests with the same time and floors.
- **Entrances** = the lobby and every floor below it (parking). **Work floors** = every floor above the lobby.
- **Morning (`up_peak`)**: with probability `lobby_share` (default 0.8) a person arrives from outside and goes to
  a work floor (all equally likely). Of those, a fraction `parking_share` (default 0.3) starts at a parking floor
  (parking floors equally likely; straight up, no stop at the lobby) and the rest start at the lobby.
  A fixed `parking_share` keeps the lobby dominant no matter how many parking floors the building has.
  Otherwise a person already inside moves between two different work floors.
- **Evening (`down_peak`)** = morning trips reversed. **`lunch`** = half morning, half evening trips.
  **`mixed`** = morning → lunch → evening, one third of the duration each.
