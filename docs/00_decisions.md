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
| GUI | pygame (animation) + matplotlib (result charts). Simple, not fancy. We install **pygame-ce** (same API, `import pygame`): classic pygame has no ready-made builds for new Python versions. Don't install both |
| Simulator ↔ algorithm communication | WiFi-style: TCP socket, one JSON message per line, message bodies as defined in the contract |
| Documentation language | English |

## Hardware
- At first we had no ESP32 board, so the design was made ready for one without it. **We got a board on
  2026-12-07**, so step 11 is tested on real hardware (testing strategy §4.10).
- **Board: Waveshare ESP32-C6-Zero** (ESP32-C6, 4 MB flash). What matters for us:
  - **RISC-V single core, no FPU**: `double` math is done in software. Still IEEE-754, so decisions should match
    the PC host exactly; it is only slower, which lock-step timing hides.
  - **WiFi 2.4 GHz only** (WiFi 6). Use a 2.4 GHz network, e.g. a phone hotspot; university networks with a login
    page or WPA2-Enterprise (eduroam) will not work. PC and board must be on the same network.
  - **USB-C is the chip's own USB** (no USB-to-serial chip): to see `Serial` output, build with
    `-DARDUINO_USB_CDC_ON_BOOT=1`. If flashing hangs on "Connecting...", hold BOOT while plugging in.
- **Step 11 done (2026-12-07)**: `allocator/esp32` runs the allocator on the board; its output is byte-identical
  to the PC host for both strategies (`results/esp32/summary.md`). Experiments still run on the PC host.
- **WiFi smoke test (2026-12-07, `tools/esp32_wifi_test/`)**: builds, flashes, joins WiFi, and echoes JSON lines from
  the PC over TCP port 5555. Known-good settings and what we learned:
  - The **official** PlatformIO `espressif32` platform works (Arduino core for the C6 included); no `pioarduino` needed.
    `board = esp32-c6-devkitc-1` **plus `board_upload.flash_size = 4MB`**: that board definition assumes 8 MB, and
    the C6-Zero then boot-loops with "Detected size(4096k) smaller than ... Probe failed".
  - Windows path limit again: the C6 libraries have very deep paths, so set `PLATFORMIO_CORE_DIR=C:\pio` (and
    `PLATFORMIO_BUILD_DIR=C:\pio\b` if the project is in a deep folder). First download is ~2 GB.
  - Board at boot: 160 MHz, ~383 KB free heap, ~327 KB after WiFi is up. WiFi alone uses 79 % of the default
    1.25 MB app partition; if the allocator does not fit, use `board_build.partitions = huge_app.csv` (3 MB app).
  - **Latency (PC → board → PC, one short line, iPhone hotspot)**: 133 ms by default; 88 ms with
    `WiFi.setSleep(false)`; **18 ms** with also `client.setNoDelay(true)` and **one `write` per reply** (two writes
    per reply hit Nagle + delayed ACK). The firmware must do all three.
  - Start the TCP server when WiFi **becomes** connected (check in `loop()`), not only in `setup()`: WiFi may come
    up late or reconnect after a drop, and otherwise the port refuses connections.
  - Network: the university WiFi does not work (login page / client isolation); a phone hotspot does
    (iPhone: turn on "Maximize Compatibility"). PC and board on the same hotspot.
- The C++ allocation core is **plain portable C++** (no Arduino/ESP headers), with two thin wrappers:
  - **PC host**: a local program the simulator connects to over TCP. Used for development, tests and experiments.
  - **ESP32 firmware**: the same core behind a WiFi TCP server on the board (step 11).
- The simulator does not know which of the two it is talking to: `--allocator <esp-ip>:5555` instead of `--launch`.
- **WiFi, not BLE**: the assignment allows either. WiFi keeps the same TCP + JSON-lines protocol as the PC host,
  so nothing changes on the simulator side; BLE would need a second client and small packets.
- **Experiments stay on the PC host.** Simulated time is lock-step (the simulator waits for every reply), so the
  board gives the same decisions, only slower in wall-clock time. The board run is a check that it works and agrees
  with the PC host, not a source of results.
- Flashing is not one-time: the firmware can be re-flashed over USB (`pio run -t upload`) as often as needed.
  WiFi credentials go in `allocator/esp32/include/secrets.h` (git-ignored), so each of us flashes with their own network.

## Protocol and timing (details in docs/02_high_level_design.md)
- Messages are wrapped as `{"type": ..., "body": <contract object>}`, one JSON per line, lock-step (send, wait for reply).
- The simulation runs in **simulation time** (not wall clock), with a fixed time step `dt`.
- The allocator offers two strategies: `NearestCar` (baseline) and `MarginalCost` (our method),
  both defined in `docs/05_allocation_method.md`. MarginalCost weighs waiting and riding time equally (α = 1),
  matching the objective; a different α is only an experiment.

## Simulation rules not fixed by the contract
- **When `ElevatorState` is sent**: at every stop of every elevator, and for all elevators right before every `Request`.
- **Weight capacity**: assume an average passenger weighs **80 kg**. An elevator is a candidate only if it has room for one more passenger by both `max_persons` and `max_weight_kg` (remaining ≥ 80 kg). The allocator estimates the load *at the moment of pickup* from its internal model, not only the current `load_kg`.
- **Full elevator**: the allocator should avoid assigning a car that will be full, but it can still happen (as in real life).
  When a car arrives full, the passenger stays and, per the contract, sends a new `Request` (new `request_id`) when that car leaves.
  In `output.csv` the original request then has only an `ASSIGN` row. The simulator keeps its own link between the
  two requests, and our metrics count the passenger's total time from their **first** request.
- **Stop order is decided by the car, not by the allocator** (collective control, rules R1–R6 in
  `docs/03_low_level_design.md` §3.1). The Python `Car` and the C++ `CarModel` must implement the same rules,
  otherwise the allocator's estimates are wrong.
- **Time step**: `dt = 0.1` s by default. It sets how often the simulation dispatches requests and looks at
  the cars. The cars themselves run in continuous time (every phase has an exact end time), so PICKUP /
  DROPOFF carry **exact** times (written with 2 decimals), not times rounded to the tick.
- **Committed target (R7)**: a moving car does not change its target; new calls are planned from there.
  Idle car with calls at equal distance up and down: goes **up** first. Exact rules: LLD §3.1.1.
- **Re-request id**: `"<original_id>-<n>"`, n = 2, 3, … (e.g. `R12-2`). Links are saved in a side file
  `links.csv` (`request_id,original_request_id`), never in `output.csv`.
- **Sort order of requests** (contract §11, rule R6): by `time_s` as a number, then by `request_id` as a
  **plain string, character by character** (not by the number inside it). So `R10 < R2` and `R100 < R101 < R99`,
  and a re-request id sorts like any other string (`R12-2 < R120`, because `-` comes before digits).
  This order is used for `requests.csv`, for the order the simulator sends requests, and in the allocator.
  - Python: the natural `str` comparison (`Request` is `order=True` with fields `time_s, request_id`).
  - C++: `std::string::operator<` / `std::string::compare` (byte-wise). Do **not** use a "natural" or numeric
    compare, and do not parse the number out of the id. For ASCII ids the two languages give the same order
    (and UTF-8 byte order equals code-point order, so they agree for any id).
  - `time_s` is compared after parsing from the 2-decimal text, so equal text means equal time on both sides.
- **Randomness**: the generator uses `random.Random(seed)`; in the simulator each car has its own stream
  `random.Random(seed * 1000 + car_index)` for boarding times. The allocator uses `boarding_time_s.mean` only.
- **Tie-breaking between cars** (details in `docs/03_low_level_design.md` §3.4): main score within
  `0.5` s of the best → earlier pickup of the new passenger → fewer assigned passengers → config order.
  The 0.5 s tolerance was checked in the experiments against 0 and 2 s (`results/experiments/tie_tolerance.md`):
  the average total time changes by less than 0.2 %, and 2 s is slightly worse, so we keep 0.5 s.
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

## C++ allocator
- Libraries are single headers vendored in `allocator/third_party/` (no download at build time):
  ArduinoJson 7.4.2 (JSON, works on PC and ESP32) and doctest 2.4.12 (unit tests), both MIT.
- ArduinoJson has **one local patch**: every decimal is parsed as `double`. Unpatched, short decimals such as
  `0.3` or `3599.99` are stored as `float` and times drift by up to 1e-4 s from the simulator's. Details and the
  test that guards it: `allocator/third_party/README.md`.
- The allocator learns what happened in a car only from `ElevatorState` (floor, queue, persons). Its `CarModel`
  explains each report by replaying the same car rules (LLD §3.3.4). Reports it cannot explain are counted, and the
  PC host prints the count; with our simulator it is 0.

## Testing (details in docs/04_testing_strategy.md)
- New code comes with its tests; a PR is merged only when all tests pass.
- CI with GitHub Actions on every PR and push to `main`: a Python job and a C++ job (build, unit tests, and the
  simulator against the real C++ host).
- Regression tolerance: 1 % of the average total time. Coverage target: 80 % (informational).
- These are starting values; change them here if experience shows they don't fit.
