# 7. Software Requirements Specification (SRS)

## 7.1 Purpose and scope

This document collects in one place what the system must do, so that each requirement can be traced to the code
that implements it and to the test or measurement that verifies it. The requirements themselves come from the
assignment (its ToDo list and problem statement) and from the class contract (`CONTRACT.md`); the detailed
definitions stay in the documents referenced below.

**The system**: a destination-dispatch elevator system. Passengers enter their destination floor when they call;
an allocator assigns a car to each call online (when it arrives, without knowing future calls), so as to minimize
the total time from the call until arrival at the destination. It has two parts: a Python building simulator
(request generator, simulation, GUI, checker, analysis) and a C++ allocator that runs on a PC and on an ESP32 board.

**Users**: the course staff and other teams (who use the contract formats and may run our allocator or checker),
and the team itself (who runs experiments and reads the results).

## 7.2 Use cases

**Actors:** **Passenger** (calls a car with a destination; simulated in our runs) · **Operator** (the team or course
staff: sets up and runs the simulator and experiments) · **Other team** (uses the class contract, and can check
its own outputs with our checker) · **ESP32 board** (hardware that hosts the allocator).

```mermaid
flowchart LR
    P([Passenger])
    O([Operator])
    T([Other team])
    B([ESP32 board])
    subgraph Sys["Smart elevator allocation system"]
        UC1[UC-1 Call a car with a destination]
        UC2[UC-2 Define a building]
        UC3[UC-3 Generate traffic]
        UC4[UC-4 Run a simulation]
        UC5[UC-5 Check a run]
        UC6[UC-6 Analyze and compare runs]
        UC7[UC-7 Run experiments]
        UC8[UC-8 Run the allocator on the board]
    end
    P --- UC1
    O --- UC2 & UC3 & UC4 & UC6 & UC7 & UC8
    T --- UC5
    O --- UC5
    UC8 --- B
```

| UC | Actor | Story | Requirements |
|---|---|---|---|
| UC-1 | Passenger | *As a passenger, I enter my destination when I call, so that I am told which car to take and arrive soon.* If the car arrives full, I call again. | FR-5, FR-6, FR-7, FR-8 |
| UC-2 | Operator | *As an operator, I describe a building in the contract's JSON, so that every tool runs on the same building.* An invalid file is rejected with all its errors. | FR-1 |
| UC-3 | Operator | *As an operator, I generate a request list for a traffic pattern and load, so that runs are realistic and repeatable.* | FR-2, FR-3 |
| UC-4 | Operator | *As an operator, I run the building with an allocator (PC host or board), with or without the GUI, so that I get `output.csv`.* | FR-4, FR-9, FR-10, FR-12 |
| UC-5 | Operator, Other team | *As a user of the contract, I check a run's output against the seven invariants, so that I know it is valid.* | FR-11 |
| UC-6 | Operator | *As an operator, I compare the metrics of two runs, so that I can see which method is better.* | FR-13 |
| UC-7 | Operator | *As an operator, I run a whole experiment plan with both methods on the same requests, so that I get the tables and charts for the report.* | FR-14 |
| UC-8 | Operator, ESP32 board | *As an operator, I flash the allocator to the board and point the simulator at it over WiFi, so that the real hardware makes the decisions.* | FR-9, FR-15 |

## 7.3 Functional requirements

| ID | Requirement | Source | Implemented in | Verified by |
|---|---|---|---|---|
| FR-1 | Load a building configuration in the contract format and reject an invalid one: schema errors (missing or extra keys, wrong types or ranges) and the rules of contract §13, all reported together. | Contract §4–§7, §13; ToDo 6 | `simulator/config.py` | `simulator/tests/test_config.py` |
| FR-2 | Generate a time-based request list from the configuration: traffic profile (`uniform`, `up_peak`, `down_peak`, `lunch`, `mixed`), rate, duration, groups, lobby and parking shares; only floor pairs some car serves; reproducible from the seed. | ToDo 7 | `simulator/generator.py` | `simulator/tests/test_generator.py` |
| FR-3 | Read and write `requests.csv` exactly as in contract §11, and reject `src == dst`, duplicate ids, unsorted rows, negative times and floor pairs no car serves. | Contract §11, §13 rule 6; ToDo 7 | `simulator/requests_io.py` | `simulator/tests/test_requests_io.py` |
| FR-4 | Simulate the building in continuous time: the contract's motion model (acceleration, maximum speed, deceleration), door times, random boarding times, and the shared car rules R1–R7 (stop calls, collective control, idle car, stop sequence, capacity, order of processing, committed target). | Contract §7; ToDo 8; `docs/03_low_level_design.md` §3.1 | `simulator/motion.py`, `simulator/stop_rules.py`, `simulator/car.py`, `simulator/simulation.py` | `test_motion.py`, `test_motion_cases.py`, `test_stop_rules.py`, `test_car.py`, `test_simulation.py` (in `simulator/tests/`) |
| FR-5 | Send each request to the allocator at its time; the allocator answers with one car that serves both `src` and `dst`. The assignment is final. | Contract §9, §10, §13 rule 8; problem statement | `allocator/core/src/allocator_core.cpp`, `allocator/core/src/strategy.cpp` | `allocator/tests/test_allocator_core.cpp`; checker rules 1 and 3 |
| FR-6 | Report every car's state (`ElevatorState`) to the allocator before each request and at each stop, so the allocator can correct its model. | Contract §8 | `simulator/simulation.py`, `allocator/core/src/car_model.cpp` | `test_simulation.py::test_states_before_every_request_and_at_every_stop`, `allocator/tests/test_car_model.cpp` |
| FR-7 | A passenger who finds the assigned car full stays and calls again with a new request id; the two requests are linked so the passenger is counted once. | Contract §9 | `simulator/simulation.py`, `simulator/output.py` (`links.csv`) | `test_simulation.py::test_full_car_leaves_passenger_who_re_requests`; checker rule 4 |
| FR-8 | Offer two allocation strategies, selectable at start: **MarginalCost** (our method) and **NearestCar** (baseline). | ToDo 5; `docs/05_allocation_method.md` | `allocator/core/src/strategy.cpp` | `allocator/tests/test_allocator_core.cpp` (the §5.7 example, tie-breaks, room check, `makeStrategy`) |
| FR-9 | Talk to the allocator with JSON lines over TCP (`config`, `state`, `request` → reply or `error`), the same way on the PC and on the ESP32. | ToDo 3, 11; `docs/02_high_level_design.md` | `allocator/core/src/protocol_handler.cpp`, `allocator/pc_host/`, `allocator/esp32/`, `simulator/allocator_client.py` | `allocator/tests/test_protocol.cpp`, `test_allocator_client.py`, `test_cpp_allocator.py` |
| FR-10 | Write `output.csv` exactly as in contract §12: the request columns plus the car and one row per event (`ASSIGN`, `PICKUP`, `DROPOFF`), i.e. a line for each stop with the elevator id. | Contract §12; ToDo 10 | `simulator/output.py` | `test_checker.py::test_output_file_round_trip`, `test_simulation.py` (CLI tests) |
| FR-11 | Check any run against seven invariants (one assignment per request, event order, car serves the floors, every passenger delivered, capacity, physically possible motion, sorted rows), as a library and a CLI command. | `docs/04_testing_strategy.md` §4.5 | `simulator/checker.py` | `simulator/tests/test_checker.py` (each rule has a failing case) |
| FR-12 | Show the run in a GUI: cars, doors, waiting passengers and assignments, with speed control; the GUI must not change the run. | ToDo 8 | `simulator/gui.py` | `simulator/tests/test_gui.py` (incl. `test_gui_does_not_change_the_run`) |
| FR-13 | Compute the metrics of a run (average and 95th percentile of total time, waiting, riding, maximum wait, re-requests, stops) and compare runs. | Contract §12 (metrics); ToDo 12 | `simulator/metrics.py`, `simulator/__main__.py` (`analyze`) | `simulator/tests/test_metrics.py` |
| FR-14 | Run an experiment plan: every scenario and seed with both strategies on the same requests, check every run, and write tables and charts. | ToDo 8, 12; `docs/04_testing_strategy.md` §4.9 | `simulator/experiments.py`, `simulator/charts.py` | `simulator/tests/test_experiments.py` |
| FR-15 | Run the allocator on an ESP32 board that the PC simulator reaches over WiFi. | ToDo 11 | `allocator/esp32/` | Manual board checks, `docs/04_testing_strategy.md` §4.10; `results/esp32/summary.md` |

## 7.4 Non-functional requirements

| ID | Requirement | Verified by | Status |
|---|---|---|---|
| NFR-1 **Determinism** | The same configuration, requests and strategy give a byte-identical `output.csv`; the same seed gives the same requests. | `test_simulation.py::test_same_seed_same_output`, `test_cpp_allocator.py::test_same_input_gives_identical_output`, `test_generator.py::test_same_seed_same_requests`; re-running both experiment plans reproduces the committed results | Met |
| NFR-2 **Python ↔ C++ consistency** | The allocator's car model predicts what the simulator's car does: shared cases in `tests/shared/` agree within 1e-9 (motion) and 0.01 s (cost). | `test_motion_cases.py`, `test_cost_cases.py`, `test_stop_rules.py` and their C++ counterparts | Met |
| NFR-3 **Quality of allocation** | MarginalCost gives a lower average total time than NearestCar. | `test_cpp_allocator.py::test_marginal_cost_is_not_worse_than_nearest_car`; experiments: 20.7 % lower (99 of 100 runs) in the first building, 21.7 % (75 of 75) in the second (`docs/06_results.md`) | Met |
| NFR-4 **No silent regressions** | The average total time of fixed runs does not move by more than 1 % unless the baseline is updated on purpose. | `simulator/tests/test_regression.py`, `tests/regression/baseline.json` | Met |
| NFR-5 **Real-time response** | The allocator answers fast enough for a passenger at a keypad (well under a second). | Measured: on the PC 1.75 ms per request on average (8 cars, 64 floors, 2,359 passengers, incl. TCP on localhost; a one-off measurement during the final review, not a committed test); on the ESP32 ~15–18 ms per WiFi round trip (`results/esp32/summary.md`, `docs/06_results.md` §6.7) | Met |
| NFR-6 **Fits the microcontroller** | The allocator runs within the ESP32's memory without leaking. | ~35 KB used by a heavy run out of ~320 KB free; free heap returns to the same value after each client (`results/esp32/summary.md`) | Met |
| NFR-7 **Portability** | One C++ allocator core, without OS dependencies, builds for the PC and the ESP32 and gives the same decisions. | ESP32 output byte-identical to the PC for both strategies (`results/esp32/summary.md`) | Met |
| NFR-8 **Robust input handling** | Invalid input (configuration, requests, protocol messages) is rejected with a clear message and a non-zero exit code, never a crash or a silent wrong run. | `test_config.py`, `test_requests_io.py`, `allocator/tests/test_protocol.cpp`, `test_simulation.py::test_cli_run_reports_unreachable_allocator` | Met |
| NFR-9 **Contract compliance** | All files and messages follow `CONTRACT.md` exactly (no extra keys); the contract is never changed. | `test_config.py::test_extra_key_rejected`, `test_requests_io.py::test_contract_example_reads`, `test_requests_io.py::test_to_message_matches_contract`, protocol tests | Met |
| NFR-10 **Maintainability** | Every pull request runs both test suites and the end-to-end and regression tests in CI. | `.github/workflows/tests.yml` (jobs `python` and `cpp`) | Met |

## 7.5 Constraints and assumptions

- **Online and final**: each request is assigned when it arrives, without knowledge of future requests, and the
  assignment cannot be changed (contract §10).
- **Fixed contract**: the class contract defines every file and message format and must not be modified.
- **Model**: motion, doors and boarding follow the contract's model; 80 kg per person for the weight limit.
  The full list of constraints and assumptions is in `docs/01_problem_definition.md` §1.7 and §1.9.

## 7.6 Out of scope

- Sensors and faults (vibration, door obstruction, load weighing, a car out of service); the simulator knows each
  car's exact state (`docs/06_results.md` §6.8).
- Learning traffic patterns or moving idle cars ahead of demand (rule R3: an idle car stays where it is); listed as a
  possible improvement (`docs/06_results.md` §6.9).
- Re-assigning a passenger to another car after the reply (not allowed by the contract).
- Controlling real elevator hardware.

## 7.7 Traceability to the assignment's ToDo list

| # | ToDo item | Where |
|---|---|---|
| 1 | Repo | This repository |
| 2 | Formal definition of the optimization problem | `docs/01_problem_definition.md` |
| 3 | High-level design | `docs/02_high_level_design.md` |
| 4 | Low-level design | `docs/03_low_level_design.md` |
| 5 | Allocation method | `docs/05_allocation_method.md`; FR-8 |
| 6 | Simulation parameters as JSON | `CONTRACT.md`, `config/`; FR-1 |
| 7 | Time-based request list and generator | FR-2, FR-3 |
| 8 | Full building simulation and GUI | FR-4 – FR-7, FR-12 |
| 9 | Testing strategy | `docs/04_testing_strategy.md`; FR-11, NFR-1 – NFR-4 |
| 10 | Simulator output format | FR-10 |
| 11 | Allocation on the ESP32 over WiFi | FR-9, FR-15, NFR-5 – NFR-7 |
| 12 | Conclusions | `docs/06_results.md`; FR-13, FR-14 |
