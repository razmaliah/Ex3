# 2. High-Level Design

The system has two independent sides that talk **only** through the class contract (`CONTRACT.md`):

- **PC side (Python)** – everything that models the world: config, request generation, the building simulation, output files, GUI and analysis.
- **Allocator side (C++)** – the "brain" that decides which car serves each request. The same C++ code runs either as a program on the PC or on an ESP32.

The simulator never knows *how* the allocator decides, and the allocator never knows whether it is fed by a simulator or by a real building.
This is what lets the same algorithm run on any building described by a contract config.

## 2.1 Component diagram

```mermaid
flowchart LR
    subgraph PC["PC side (Python)"]
        CFG[ConfigLoader<br/>schema + rules §13]
        GEN[RequestGenerator]
        SIM[Simulator<br/>engine + building model]
        AC[AllocatorClient]
        OUT[OutputWriter]
        MET[MetricsAnalyzer]
        GUI[GUI<br/>pygame live view]
        CH[Charts<br/>matplotlib]
    end

    subgraph ALLOC["Allocator side (C++)"]
        PROTO[ProtocolHandler]
        CORE[AllocatorCore<br/>car models + strategies]
        HOST[PC Host<br/>TCP server]
        ESP[ESP32 Firmware<br/>WiFi TCP server]
    end

    CONFIG[(config.json)]
    REQ[(requests.csv)]
    OUTCSV[(output.csv)]

    CONFIG --> CFG
    CFG --> GEN
    GEN --> REQ
    CFG --> SIM
    REQ --> SIM
    SIM <--> AC
    AC <== "TCP, JSON lines" ==> HOST
    AC <== "WiFi, JSON lines" ==> ESP
    HOST --> PROTO
    ESP --> PROTO
    PROTO --> CORE
    SIM --> OUT --> OUTCSV
    SIM --> GUI
    OUTCSV --> MET --> CH
```

Only one of *PC Host* / *ESP32 Firmware* is used in a given run. Both wrap the same `ProtocolHandler` + `AllocatorCore`.

## 2.2 Components

### PC side (Python)

| Component | Responsibility | Input → Output |
|---|---|---|
| **ConfigLoader** | Load a config file, validate it against `config/elevator-contract.schema.json`, then check the contract rules the schema can't check (§13: unique ids, car floors ⊆ building floors, `initial_floor` valid, …). Expand `Floors` ranges into explicit floor sets. | `config.json` → validated config objects |
| **RequestGenerator** | Create a time-based list of requests from the config (building floors, `lobby_floor`, `building_type`, `occupants`, `seed`) plus our own traffic parameters (duration, rate, profile – not part of the contract). Guarantees every request has at least one car serving both `src` and `dst`. | config + traffic params → `requests.csv` |
| **Simulator** | Runs the building in simulation time: moves cars (trapezoidal motion), opens/closes doors, boards and drops passengers (boarding times drawn from `seed`), enforces capacity (80 kg per passenger), handles full-car re-requests. Sends requests and state reports to the allocator and applies its answers. | config + `requests.csv` → events |
| **AllocatorClient** | The simulator's only link to the allocator. Wraps the messages in the protocol (§2.4) and sends them over TCP. Can also start the PC host process automatically. | `Request` / `ElevatorState` → `Response` |
| **OutputWriter** | Writes `output.csv` exactly as in the contract (`ASSIGN`, `PICKUP`, `DROPOFF` rows). Keeps a side file linking re-requests to the original request (for our metrics only). | events → `output.csv` |
| **GUI** | Live animation: building shaft per car, car position, doors, passengers waiting per floor, current time and running average of total time. Can run faster than real time or be turned off. | simulator state → screen |
| **MetricsAnalyzer** + **Charts** | Read `output.csv` and compute total / waiting / ride time statistics (§1.6 of the problem definition), compare runs (e.g. baseline vs. smart strategy) and draw charts. | `output.csv` files → tables, charts |

### Allocator side (C++)

| Component | Responsibility |
|---|---|
| **AllocatorCore** | Portable C++ (no Arduino / OS headers). Holds an internal model of every car (floor, stop queue, assigned passengers, estimated load), updates it from its own decisions and corrects it from `ElevatorState` reports. Chooses a car for each `Request` using a pluggable **strategy**: `NearestCar` (baseline) and `MarginalCost` (our method, step 5). |
| **ProtocolHandler** | Parses one incoming JSON line, checks the message, calls the core, builds the JSON reply. Shared by both hosts. Uses **ArduinoJson** (header-only, works on PC and ESP32). |
| **PC Host** | Small program: opens a TCP server on `localhost`, passes each line to the ProtocolHandler. Stands in for the ESP32. Strategy chosen by command-line argument. |
| **ESP32 Firmware** | Connects to WiFi, opens a TCP server, passes each line to the same ProtocolHandler. Step 11; tested on a real board (testing strategy §4.10). |

## 2.3 Main data flow (one run)

1. **Generate** (optional): `RequestGenerator` reads `config.json` → writes `requests.csv`.
2. **Start**: Simulator loads `config.json` and `requests.csv`, starts / connects to the allocator, and sends the config.
3. **Loop** in simulation time, with a fixed time step `dt`:
   - for each request whose `time_s` has come: send fresh `ElevatorState` of all cars, then the `Request`; receive the `Response`; write an `ASSIGN` row; add the stop to the chosen car.
   - advance every car by `dt` (move / doors / boarding);
   - when a car stops: write `PICKUP` / `DROPOFF` rows, send its `ElevatorState`;
   - if a passenger doesn't fit: when the car leaves, create a new `Request` (new `request_id`).
4. **End** when all requests are delivered: close the connection, flush `output.csv`.
5. **Analyze**: `MetricsAnalyzer` reads `output.csv` → statistics and charts.

**Simulation time vs. real time:** the simulation does not wait for the wall clock. Every message carries `time_s`, so the allocator works in simulation time too. A run of hours of building traffic takes seconds, and results are fully reproducible for the same `seed` and `requests.csv`.

## 2.4 Communication protocol

The contract defines the message *bodies* but not how they travel. Since contract objects may not contain extra keys, each message is wrapped in a small envelope:

```json
{"type": "<message type>", "body": { ...contract object... }}
```

- Transport: TCP. One message = one line of UTF-8 JSON terminated by `\n`.
- Lock-step: the simulator sends one message and waits for its reply before sending the next. Simple, deterministic, no threads.

| Simulator → Allocator | `body` | Reply |
|---|---|---|
| `config` | `SimulationConfig` | `{"type":"ack"}` — resets all internal state |
| `state` | `ElevatorState` | `{"type":"ack"}` |
| `request` | `Request` | `{"type":"response","body": Response}` |

On any invalid message the allocator replies `{"type":"error","body":{"message":"..."}}` and the simulator stops the run.

```mermaid
sequenceDiagram
    participant S as Simulator
    participant A as Allocator (PC host / ESP32)
    S->>A: config {SimulationConfig}
    A-->>S: ack
    loop every request
        S->>A: state {ElevatorState} (one per car)
        A-->>S: ack
        S->>A: request {Request}
        A-->>S: response {Response}
    end
    Note over S,A: plus a state message at every car stop
```

## 2.5 Deployment modes

| Mode | Allocator runs on | Used for |
|---|---|---|
| **PC** (default) | `allocator_host` process on the same PC, `localhost:<port>` | development, tests, all experiments |
| **ESP32** | ESP32 on the same WiFi network, `<esp-ip>:<port>` | the hardware requirement (step 11) |

Switching mode = changing the address the simulator connects to. Nothing else changes.

## 2.6 Repository layout

```
Ex3/
├── CONTRACT.md                 class contract (do not modify)
├── CLAUDE.md
├── config/                     schema, example and experiment configs
├── docs/                       design documents (this file, decisions, ...)
├── simulator/                  Python package (simulator, generator, GUI, analysis)
├── tools/esp32_wifi_test/      WiFi + TCP smoke test for the board (known-good PlatformIO settings)
│   └── tests/                  pytest tests
├── allocator/                  C++
│   ├── core/                   AllocatorCore + ProtocolHandler (portable)
│   ├── pc_host/                TCP server for the PC
│   ├── esp32/                  ESP32 firmware (PlatformIO)
│   └── tests/                  C++ unit tests
└── results/                    generated requests / output files and charts from experiments
```

## 2.7 Why this design

- **Contract at every boundary** – any class member's simulator or generator can be plugged in, and our allocator can run against any contract-compliant simulator.
- **One algorithm implementation** – the C++ core runs both on PC and ESP32, so what we test in simulation is exactly what would run on the hardware.
- **Strategy pattern in the allocator** – the baseline and the smart method share everything except the decision rule, so comparing them is fair.
- **Simulation time + lock-step protocol** – deterministic, fast, and easy to test.

## 2.8 Tools needed

| Need | Tool |
|---|---|
| Python libraries | `jsonschema`, `pygame`, `matplotlib`, `pytest` |
| C++ on PC | a C++17 compiler + CMake. Verified on Raz's PC: Visual Studio Build Tools 2026 (MSVC) with its bundled CMake, used from the "x64 Native Tools Command Prompt". The build is plain CMake, so g++ also works |
| ESP32 | PlatformIO (VS Code extension) – only for compiling the firmware |
| JSON in C++ | ArduinoJson (header-only, vendored into `allocator/third_party/`) |
| C++ unit tests | doctest (header-only, vendored), run by `ctest` |
