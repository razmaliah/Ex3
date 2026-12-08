# Ex3
This repository contains all files and code for Ex3 in OOP course at Ariel University

Smart elevator allocation with destination dispatch: a Python building simulator talks over TCP to an allocation
algorithm written in C++ (the same code runs on an ESP32 board over WiFi). Start with `CLAUDE.md` and `docs/` for the
design; the results and conclusions are in [`docs/06_results.md`](docs/06_results.md), and the requirements, each
traced to its code and tests, in [`docs/07_requirements.md`](docs/07_requirements.md).

## Development setup (Python side)

Requires Python 3.11+. From the repository root:

```powershell
py -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

Run the tests:

```powershell
.\.venv\Scripts\python -m pytest
```

`.venv/` is git-ignored.

## Building the C++ allocator

Requires a C++17 compiler and CMake 3.16+. No downloads: the two libraries are vendored in `allocator/third_party/`.

**Windows** (Visual Studio Build Tools): open the *x64 Native Tools Command Prompt for VS*, `cd` to the repository
root, and use the Ninja generator that comes with Visual Studio (the default NMake generator fails when the path
contains non-ASCII characters, e.g. Hebrew folder names):

```
cmake -S allocator -B allocator/build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build allocator/build
ctest --test-dir allocator/build --output-on-failure
```

**Linux / macOS**: the same commands without `-G Ninja`.

This builds `allocator/build/allocator_host(.exe)` (the TCP allocator) and `allocator_tests(.exe)`.
Once the host is built, `pytest` also runs the end-to-end tests against it (`simulator/tests/test_cpp_allocator.py`).

## Running the allocator on the ESP32 board

The same allocator code runs on our board (Waveshare ESP32-C6-Zero) as a WiFi TCP server. Needs PlatformIO
(`.\.venv\Scripts\python -m pip install platformio`; the first build downloads ~2 GB of tools) and a **2.4 GHz**
network that both the PC and the board join, e.g. a phone hotspot (university WiFi does not work).

1. Copy `allocator/esp32/include/secrets.example.h` to `secrets.h` in the same folder and fill in the network
   (`secrets.h` is git-ignored).
2. Plug the board in over USB, then build and flash (`marginal` or `nearest`). On Windows, first set short tool
   paths, because of the 260-character path limit:

   ```powershell
   $env:PLATFORMIO_CORE_DIR = "C:\pio"; $env:PLATFORMIO_BUILD_DIR = "C:\pio\b"
   .\.venv\Scripts\pio run -d allocator\esp32 -e marginal -t upload
   .\.venv\Scripts\pio device monitor -d allocator\esp32
   ```

   The monitor prints `READY <board-ip>:5555`. Re-flashing is fine as often as needed.
3. Run the simulator against the board:

   ```powershell
   .\.venv\Scripts\python -m simulator run --config config/example.config.json --requests results/requests.csv --out results/esp32.csv --allocator <board-ip>:5555
   ```

The board gives the same output as the PC host, byte for byte (see `results/esp32/summary.md`); it is only slower.

## Running a simulation

1. **Generate requests** from a config (here 1 hour of morning traffic, 6 people per minute):

   ```powershell
   .\.venv\Scripts\python -m simulator generate --config config/example.config.json --out results/requests.csv --duration 3600 --rate 6 --profile up_peak
   ```

2. **Run** the simulator against the C++ allocator. `--launch` starts the host and stops it at the end;
   `--strategy` is `marginal` (our method) or `nearest` (the baseline). The invariant checker runs at the end.

   ```powershell
   .\.venv\Scripts\python -m simulator run --config config/example.config.json --requests results/requests.csv --out results/marginal.csv --launch allocator\build\allocator_host.exe --strategy marginal
   ```

   Add `--gui` to watch the run live: the shafts on the left, and on the right the latest assignments
   (which car each request was given), every car's planned stops, and a legend
   ([screenshot](docs/images/gui_example.png)). Keys: space = pause, ↑ / ↓ = faster / slower, Esc = stop. Without a C++ build, `--allocator first-fit` uses a simple in-process fake.
   To run the host yourself: `allocator\build\allocator_host.exe --port 5555 --strategy nearest`, then
   `python -m simulator run ... --allocator 127.0.0.1:5555`.

3. **Analyze** one or more outputs (a table, and charts with `--charts <folder>`):

   ```powershell
   .\.venv\Scripts\python -m simulator analyze results/nearest.csv results/marginal.csv
   ```

## Running the experiments

`experiment` runs the whole plan in `config/experiments.json` (5 traffic profiles x 3 loads, plus sensitivity
scenarios, 5 seeds each) for both strategies, on the **same** requests per seed, and checks every run:

```powershell
.\.venv\Scripts\python -m simulator experiment --config config/example.config.json --launch allocator\build\allocator_host.exe
```

It writes `runs.csv` (one row per run), `summary.csv`, `summary.md` (the table for the report) and two charts to
`results/experiments/`. The per-run outputs go to `results/experiments/runs/` and are not committed.
Add `--quick` for a short check (2 seeds, 10 minutes, medium load only); the full plan takes about a minute.
On Windows, if the repo is in a deep folder, the per-run paths can pass the 260-character limit: use
`--out C:\temp\ex3exp` and copy the files (not `runs/`) into `results/experiments/`.

The same command runs any building with its own plan. The second building in the report (4 identical cars, no
express car; `docs/06_results.md` §6.5):

```powershell
.\.venv\Scripts\python -m simulator experiment --config config/residence.config.json --plan config/experiments_residence.json --out results/experiments_residence --launch allocator\build\allocator_host.exe
```

A plan's loads must be named `low`, `medium` and `high`: the charts are drawn per load.

To re-check an `output.csv` against the contract rules:

```powershell
.\.venv\Scripts\python -m simulator check --config config/example.config.json --requests results/requests.csv --output results/marginal.csv
```

A passenger who found the car full sends a new request (e.g. `R153-2` for `R153`). `run` records these links in
`<out>.links.csv` (here `results/marginal.links.csv`), and `check` uses that file automatically when it exists,
so it knows `R153-2` is the same passenger as `R153`. Use `--links <file>` for a links file somewhere else.
