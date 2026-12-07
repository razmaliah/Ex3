# Allocator on the ESP32 board (step 11, testing strategy §4.10)

Board: Waveshare ESP32-C6-Zero, firmware `allocator/esp32` (same `AllocatorCore` + `ProtocolHandler` as the PC
host), WiFi through a phone hotspot. Config: `config/example.config.json` (2 cars, seed 42). Date: 2026-12-07.

## Runs

| scenario | requests | strategy | board run | same output as PC host? | board time | PC time |
|---|---|---|---|---|---|---|
| up_peak, 6/min, 10 min | 64 | marginal | checker OK (7 rules) | **byte-identical** | 6.6 s | – |
| down_peak, 10/min, 30 min | 303 (+238 re-requests) | marginal | checker OK | **byte-identical** (output and links) | 49.2 s | 1.6 s |
| same | 303 | marginal, 2 more runs | checker OK | **byte-identical** both | – | – |
| same | 303 | nearest (2 runs) | checker OK | **byte-identical** both | – | – |

Metrics of the heavy scenario on the board (same as on the PC, since the outputs are identical): MarginalCost
289.5 s average total time vs NearestCar 585.4 s, re-requested passengers 63 vs 115.

## What this shows

- **Same decisions as the PC**: identical `output.csv` and `links.csv` for every run. The board has no FPU, so
  `double` math is done in software, but it is IEEE-754 like the PC, so the experiments in `results/experiments/`
  describe exactly what runs on the board.
- **Wall time** is ~30x the PC (WiFi round trips of ~15 ms x 2,000–3,200 messages per run, plus software doubles). The simulator
  is lock-step, so this changes nothing in the results.
- **Memory** (from `serial_marginal.log`): 383 KB free at boot, ~320 KB after `config`, back to ~323 KB after each
  client (no leak over repeated runs). Lowest free heap during a heavy run: ~289 KB, so a run uses ~35 KB.
  The firmware uses 83 % of the default 1.25 MB app partition (WiFi alone is 79 %).
- **Car model on the board**: 0 unexplained state reports in every run (printed when the client leaves).

## Files

- `*.requests.csv`: the inputs. `*.esp32.csv` / `*.links.csv`: the outputs from the board.
- `serial_marginal.log`: the board's serial output for two heavy runs (IP address removed).

## How to reproduce

```powershell
# 1. flash (see allocator/esp32/platformio.ini for secrets.h and the Windows path note)
cd allocator\esp32; pio run -e marginal -t upload; pio device monitor     # note the IP in the READY line
# 2. run against the board, then the same input against the PC host, and compare
.\.venv\Scripts\python -m simulator run --config config/example.config.json --requests results/esp32/down_peak_high.requests.csv --out out/esp32.csv --allocator <board-ip>:5555
.\.venv\Scripts\python -m simulator run --config config/example.config.json --requests results/esp32/down_peak_high.requests.csv --out out/pc.csv --launch allocator\build\allocator_host.exe --strategy marginal
Get-FileHash out/esp32.csv, out/pc.csv
```
