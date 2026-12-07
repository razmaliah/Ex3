# 4. Testing Strategy

How we make sure the system is **correct** (follows the contract and the physics), **consistent**
(Python simulator and C++ allocator agree), **deterministic** (same input → same output) and
**good** (our allocation method beats the baseline). Class names refer to `docs/03_low_level_design.md`.

## 4.1 What can go wrong (risks → tests)

| Risk | Example | Caught by |
|---|---|---|
| A component breaks the contract | extra key in a message, wrong CSV header, unsorted rows | contract tests (4.3) |
| Wrong physics / timing | travel time off, PICKUP stamped before doors open | unit tests, scenario tests (4.2, 4.4) |
| Simulator produces an impossible run | car over capacity, passenger dropped at the wrong floor | invariant checker (4.5) |
| Python and C++ disagree | different stop order → allocator's estimates are wrong | cross-language tests (4.6) |
| Simulator ↔ allocator link fails | malformed line, timeout, unknown elevator id | integration tests (4.7) |
| Results change silently | a refactor changes the average total time | determinism / regression (4.8) |
| Our method is not actually better | MarginalCost worse than NearestCar | experiments (4.9) |

## 4.2 Unit tests

Every module gets tests in the same PR that adds it. One behaviour per test, small hand-made inputs.

| Side | Tool | Location | Covers |
|---|---|---|---|
| Python | `pytest` | `simulator/tests/` | `motion`, `config`, `requests_io`, `generator`, `Car`, `Simulation`, `OutputWriter`, `MetricsAnalyzer` |
| C++ | `doctest` (single header) via `ctest` | `allocator/tests/` | `motion`, `CarModel` (planned stops, cost, `applyState`), both strategies, tie-breaking (§3.4), JSON codec, `ProtocolHandler` |

Rules:
- Randomness only through a seeded `random.Random` / fixed seed, never the global RNG.
- No sleeps and no wall-clock time in tests (simulation time only).
- Floating point compared with a tolerance (`pytest.approx`, `doctest::Approx`).

## 4.3 Contract conformance

The contract is shared with the whole class, so we check it mechanically, not by eye:
- **Config**: `ConfigLoader` validates against `config/elevator-contract.schema.json` and the §13 rules (done, step 6).
- **Messages**: in test runs, every `Request`, `ElevatorState` and `Response` body that crosses the socket is
  validated against its `$defs` entry in the schema (a debug flag in `TcpAllocatorClient`).
- **Files**: `requests.csv` and `output.csv` rows are validated against `RequestsCsvRow` / `OutputCsvRow`
  plus the exact header and sort order.
- **Negative tests**: files/messages with an extra key, a missing key, a wrong type must be rejected.

## 4.4 Scenario tests (known expected answer)

Small hand-made cases in `tests/scenarios/<name>/` (`config.json`, `requests.csv`, `expected.json`).
`expected.json` lists the expected car per request and expected PICKUP/DROPOFF times computed by hand
from the motion formula (with `boarding_time_s.std = 0` so times are exact).

| Scenario | What it checks |
|---|---|
| `single_passenger` | one request, one car: exact PICKUP/DROPOFF times |
| `opposite_directions` | car going up does not pick up a down passenger on the way (R1, R2) |
| `same_floor_group` | 3 people at once: one stop, boarding times add up (R4) |
| `full_car` | `max_persons = 1`: second passenger is left behind and re-requests `R2-2` (R5) |
| `skip_floor_car` | E2 serves only 0 and 10–20: a request 0→5 must go to E1 (§13.8) |
| `equal_time_requests` | equal `time_s` processed by `request_id` (R6) |
| `tie_break` | two identical idle cars: config order wins (§3.4) |
| `basement_parking` | trips from −2 go straight up, no stop at the lobby |

The same scenarios run against **both** strategies; only the expected car may differ.

## 4.5 Invariant checker (any run, any size)

`simulator/checker.py` reads `config.json`, `requests.csv`, `output.csv` (and `links.csv`) and checks rules that
must hold in **every** run, so it works on long random runs where nobody knows the expected answer:

1. Every request has exactly one `ASSIGN`, at its `time_s`, at `floor = src`.
2. Every delivered request has `ASSIGN ≤ PICKUP < DROPOFF`, `PICKUP` at `src`, `DROPOFF` at `dst`, all with the same car.
3. The assigned car serves `src` and `dst`.
4. Every passenger (following re-request links) is eventually delivered.
5. Replaying PICKUP/DROPOFF in time order, no car ever exceeds `max_persons` or `max_weight_kg` (80 kg each).
6. A car is never at two floors at the same time, and two consecutive stops of one car are at least
   `travel_time + door times` apart.
7. Rows are sorted by `time_s`.

The checker runs at the end of every integration test and every experiment. It is also a tool for
other teams' outputs (it only depends on the contract).

## 4.6 Cross-language consistency (Python ↔ C++)

The allocator can only estimate well if `CarModel` (C++) predicts what `Car` (Python) does.
Shared test data in `tests/shared/`, read by **both** test suites:

- `motion_cases.json`: `(distance, v, a) → expected time`, generated once from `motion.py`.
  Both sides assert equal within `1e-9`.
- `stop_order_cases.json`: car state + assigned passengers → expected `queue()` / `plannedStops()`.
  Covers R1–R3: direction keeping, reversal, opposite-direction pickups, idle car.
- `cost_cases.json`: small situations with the expected dry-run times and cost (from a hand calculation).
  The Python test replays them on the real `Car`; the C++ test checks `CarModel::dryRun` (tolerance 0.01 s).

When a shared case fails on one side only, that side has a bug, or the rules in §3.1 are ambiguous
(then fix the doc first).

## 4.7 Integration tests

| Test | Setup | Checks |
|---|---|---|
| Simulator + fake allocator | `FirstFitAllocator` in-process | full run finishes, checker passes |
| Protocol replies and errors | C++ `test_protocol.cpp` feeds lines to `ProtocolHandler`: bad JSON, unknown `type`, extra key, wrong types, request before config, unknown elevator id, contract §13 rules | exact reply lines; errors are `{"type":"error",...}` |
| Host over TCP | `simulator/tests/test_cpp_allocator.py` starts the real `allocator_host` | round trip, error reply raises `AllocatorError` |
| End-to-end | real `allocator_host` (both strategies) + simulator on 15-minute `up_peak` and `mixed` runs, every message checked against the schema | checker passes, everyone delivered |
| Determinism | the same run twice with the C++ host | identical events |

The tests that need the C++ host are skipped automatically (`pytest.mark.skipif`) when it is not built.
They find it through the environment variable `ALLOCATOR_HOST`, or in `allocator/build/`.

## 4.8 Determinism and regression

- Same `config.json` + `requests.csv` + strategy → **byte-identical** `output.csv`. Tested by running twice.
- Generator: same seed → identical `requests.csv` (done, step 7).
- `tests/regression/baseline.json` stores the metrics of a few fixed runs (3 scenarios x 2 strategies, 10
  minutes each, with the C++ host). `simulator/tests/test_regression.py` recomputes them and fails if the average
  total time changes by more than the agreed tolerance (4.11); it runs in the CI C++ job. Intentional changes
  update the baseline in the same PR (`python -m simulator.tests.test_regression`), with a sentence explaining why.
- The committed experiment results are a second, larger check: re-running the plan (4.9) reproduces
  `results/experiments/runs.csv` and `summary.md` byte for byte.

## 4.9 Quality experiments (not pass/fail)

Run for the final report (step 12), saved under `results/`:
- profiles `uniform`, `up_peak`, `down_peak`, `lunch`, `mixed`; rates low / medium / high;
- at least 5 seeds per setting, report mean ± std;
- `NearestCar` vs `MarginalCost`: average and p95 total time, max wait, re-requests;
- sensitivity: tie tolerance (0 / 0.5 / 2 s), `lobby_share`, `parking_share`.

The plan is `config/experiments.json` and is run with `python -m simulator experiment` (README). Runs are
paired: every strategy gets the same requests for a given scenario and seed, and `summary.md` reports, besides
mean ± std, in how many seeds `MarginalCost` beat `NearestCar`. The invariant checker runs on every run, and the
command fails if any run has a violation. Results are committed in `results/experiments/` (not the per-run files).
Status: all done. The tie-tolerance sensitivity was run by building the host three times (0 / 0.5 / 2 s,
MarginalCost only); results and how to reproduce are in `results/experiments/tie_tolerance.md`. The result is
not sensitive to it (mean change under 0.2 %), so the value stays 0.5 s.
The same grid was also run on a second building (`config/residence.config.json`, 4 identical cars, loads scaled
per car; plan `config/experiments_residence.json`, results in `results/experiments_residence/`, report §6.5).

One sanity test is pass/fail: on a medium `up_peak` run, `MarginalCost` average total time must not be
worse than `NearestCar`. If it is, something is wrong in the cost estimate.

## 4.10 ESP32

We have a board (Waveshare ESP32-C6-Zero, since 2026-12-07; notes in decisions "Hardware"). The checks, from
cheapest to the real thing:

1. **Compiles**: `pio run` in `allocator/esp32/` (can also run in CI, no board needed).
2. **Fits in memory**: ArduinoJson 7's `JsonDocument` grows as needed (there is no fixed capacity to check on
   the PC), so memory is measured on the board instead: the firmware prints the free heap at boot, after
   `config` and after each client. Measured: ~35 KB used by a heavy run out of ~320 KB free, no leak over
   repeated runs (`results/esp32/summary.md`).
3. **Talks over WiFi**: after flashing, the serial monitor (`pio device monitor`) shows the board's IP;
   `python -m simulator run ... --allocator <esp-ip>:5555` on a short scenario finishes and passes the checker.
4. **Same decisions as the PC host**: the same `config.json` + `requests.csv` + strategy, once with the PC host and
   once with the board. Expected: **byte-identical** `output.csv` (same code; the board uses IEEE-754 doubles too).
   If they differ, the metrics must agree within the regression tolerance (4.11) and both outputs must pass the
   checker; the difference is then explained in the results.
5. **Free heap**: the firmware prints free heap after `configure` and after a long run; it must not keep falling.

Steps 3–5 are manual (they need the board and a WiFi network); their outputs are saved under `results/esp32/`.

Status (2026-12-07, details in `results/esp32/summary.md`):
- 1 (compiles), 3 (WiFi run passes the checker), 4 (**byte-identical** to the PC host: 10-min and 30-min high-load
  scenarios, both strategies, repeated runs) and 5 (free heap returns to the same value after each client) pass.
- 2 is covered by the real board instead of a PC test: the example config and a 303-request high-load run use
  ~35 KB of heap out of ~320 KB free.
- Before the allocator, a WiFi smoke test (`tools/esp32_wifi_test/`) found the settings needed (decisions "Hardware").
- Not in CI: building the firmware needs a ~2 GB PlatformIO download. Build it locally after changing `allocator/core`.

## 4.11 Running tests and open decisions

```powershell
.\.venv\Scripts\python -m pytest                     # Python
cmake -S allocator -B allocator/build; cmake --build allocator/build; ctest --test-dir allocator/build   # C++
```

Rule: a PR is merged only when all tests pass on the author's machine; new code comes with its tests.

Decisions (starting values, may change if needed):
- **CI**: GitHub Actions (`.github/workflows/tests.yml`) on every PR and on pushes to `main`: a Python job (all
  pytest tests; the C++ ones skip), and a C++ job (Linux, GCC: build, `ctest`, then `test_cpp_allocator.py` against
  the host it built).
- **Regression tolerance** for 4.8: 1 % of the average total time.
- **Coverage target** for Python: 80 % of lines, measured with `pytest-cov` in CI, informational only (does not fail the build).
