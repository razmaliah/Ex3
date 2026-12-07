# 6. Results and Conclusions

## 6.1 Summary

We built a destination-dispatch elevator system end to end: a Python building simulator (request generator,
continuous-time cars, live GUI, invariant checker, analysis) and a C++ allocator that runs both on the PC and on an
ESP32 board over WiFi. Our allocation method, **MarginalCost**, assigns each new passenger to the car whose total
passenger time grows the least (`docs/05_allocation_method.md`). Compared with the classic **NearestCar** rule on the
same passengers, it lowers the average total time (call → arrival, the objective of §1.6) by **20.7 %** on average
over 100 paired runs, wins in **99 of 100**, holds on a second building with four identical cars (**21.7 %**, 75
of 75 runs, §6.5), and gives the same decisions on the ESP32 as on the PC, byte for byte.

## 6.2 Setup

- **Building** (`config/example.config.json`): floors −2 … 20, lobby at 0, two cars. `E1` serves every floor
  (13 persons, 0.8 floors/s). `E2` is an express car for the lobby and floors 10–20 only (20 persons, 1.2 floors/s).
- **Traffic** (`config/experiments.json`): five profiles (`uniform`, `up_peak` = morning, `down_peak` = evening,
  `lunch`, `mixed`) at three loads (3, 6 and 10 people per minute), 30 minutes each, plus sensitivity scenarios on
  the morning peak (share of people from the lobby, from the parking floors, and groups). 73–330 passengers per run.
- **Paired runs**: for each scenario and seed (5 seeds) the requests are generated once and both methods get the
  same passengers, so a difference comes only from the allocation. 200 runs in total.
- **Checks**: every run passes the invariant checker (§4.5): every request assigned once to a car that serves its
  floors, every passenger delivered exactly once, capacity never exceeded, and no car moving faster than its
  speed allows.

Full tables: `results/experiments/summary.md`; per-run data: `results/experiments/runs.csv`.

## 6.3 Main result

![Average total time per profile and load](../results/experiments/avg_total_by_profile.png)

| load | NearestCar avg total | MarginalCost avg total | gain | gain in waiting | gain in riding | full-car events N → M |
|---|---|---|---|---|---|---|
| low (3/min) | 72 s | 63 s | **12.0 %** | 11.0 % | 12.8 % | 0 → 0 |
| medium (6/min) | 150 s | 109 s | **24.8 %** | 27.2 % | 18.7 % | 257 → 37 |
| high (10/min) | 402 s | 287 s | **26.5 %** | 29.9 % | 8.9 % | 2,130 → 1,535 |

(averages over the 5 profiles x 5 seeds of each load)

![Gain per scenario](../results/experiments/improvement.png)

- **MarginalCost is better in every one of the 20 scenarios** (from 6.7 % in `uniform-low` to 46.4 % in
  `down_peak-high`) and in 99 of the 100 paired runs. The one exception is almost a tie: 134.0 s vs 133.1 s, 0.7 % worse
  (`up_peak-medium-groups`, seed 4).
- **The tail improves too, not only the mean**: the 95th percentile of total time is 21.7 % lower and the maximum
  wait 24.0 % lower on average. The 95th percentile is worse in only 4 of 100 runs and the maximum wait in 8, so the
  method does not buy a better average by leaving a few passengers waiting much longer.
- **The gain grows with load.** With few people almost any choice is fine. With more people, choices interact: a
  car that is "nearest" may already be carrying passengers who would be delayed by one more stop. MarginalCost
  counts that delay, and full-car events (a passenger who finds the car full and must call again) drop by 86 % at
  medium load.
- **The gain is mostly in waiting.** At high load waiting drops 30 % but riding only 9 %: the method does not move
  cars faster, it chooses better who rides with whom.

## 6.4 Where the method helps most, and least

- **Evening peak (`down_peak`) gains most: 37 % at medium load, 46 % at high.** Everyone goes down to the lobby
  from many floors. NearestCar keeps giving new calls to the car that is closest on its way down, so one car
  collects stop after stop and everyone already in it is delayed by each one. MarginalCost counts exactly that
  delay, so it spreads the calls over both cars. Both methods use the same room check (§5.5), but it is an
  estimate made at call time; the car that NearestCar overloads with stops is also the one that more often turns
  out full when it arrives, which is why full-car events drop so much.
- **Uniform traffic gains least (7–16 %).** Trips are spread over the building, so nearest is often also cheapest.
- **Sensitivity on the morning peak** (all better with MarginalCost, 5 of 5 seeds, except groups 4 of 5):
  - Lobby share 0.6 / 0.8 / 0.95: 22.7 % / 20.5 % / 18.2 %. When nearly everyone starts at the lobby the choice
    matters less (both cars end up shuttling from the lobby).
  - Parking share 0 / 0.3 / 0.6: 26.2 % / 20.5 % / 13.7 %. Parking floors (−2, −1) are served only by `E1`, which
    leaves fewer real choices for the allocator.
  - Groups (30 % of arrivals are groups of 2–4 people, i.e. 2–4 identical requests at once): 15.6 %. A greedy rule
    that assigns them one by one cannot plan for the whole group.

## 6.5 A second building

To check that the result is not a property of one building (two cars, one of them express), we ran the same plan
on a different one: `config/residence.config.json`, floors −2 … 30, **four identical cars that serve every floor**
(13 persons, 1.0 floors/s), no express car. Loads are scaled to the number of cars: 6, 12 and 18 people per minute,
i.e. 1.5 / 3 / 4.5 per car, close to the first building's 1.5 / 3 / 5 (`config/experiments_residence.json`,
same five profiles, 5 seeds, 30 minutes, 140–572 passengers per run; 150 runs, all pass the checker).

| load | NearestCar avg total | MarginalCost avg total | gain | gain in waiting | gain in riding | full-car events N → M |
|---|---|---|---|---|---|---|
| low (6/min) | 58 s | 47 s | **18.7 %** | 15.9 % | 19.5 % | 0 → 0 |
| medium (12/min) | 95 s | 81 s | **15.1 %** | 1.1 % | 25.2 % | 58 → 0 |
| high (18/min) | 187 s | 121 s | **31.1 %** | 31.1 % | 27.8 % | 1,665 → 95 |

![Second building: gain per scenario](../results/experiments_residence/improvement.png)

- **The main result holds: 21.7 % on average (20.7 % in the first building), better in all 15 scenarios and in
  75 of 75 paired runs.** It ranges from 10.3 % (`up_peak-medium`) to 50.8 % (`down_peak-high`), and the evening
  peak again gains most and uniform traffic least.
- **The tail improves even more**: the 95th percentile is 32.7 % lower and the maximum wait 48.1 % lower, and neither
  is worse in any run.
- **Here the gain is mostly in riding, not waiting.** With four cars that can all go everywhere, a passenger who
  calls probably has a car nearby either way, so waiting changes little at medium load (1.1 %). The gain comes from
  who rides together: MarginalCost avoids adding a passenger to a car that would then stop at many more floors, so
  rides are 25 % shorter. In the first building, with only two cars, the choice mattered more for waiting.
- **The gain does not grow steadily with load**: 18.7 % → 15.1 % → 31.1 %. At high load the difference jumps,
  because NearestCar starts to overload single cars (1,665 full-car events, against 95).
- **MarginalCost makes fewer stops here** (1–5 % fewer, by profile), the opposite of the first building, where it made
  3–8 % more. So extra stops are a property of the building, not of the method.

Full tables: `results/experiments_residence/summary.md`; per-run data: `results/experiments_residence/runs.csv`.

## 6.6 Robustness of the parameter we chose

The tie tolerance (scores closer than 0.5 s count as equal, §3.4) was a guess. We re-ran the whole plan with 0 and
2 s (`results/experiments/tie_tolerance.md`): the average changes by +0.05 % and −0.19 %, and with 0 s 94 of 100
runs give exactly the same average total time as with 0.5 s. The conclusion does not depend on this parameter, so it stays 0.5 s.

## 6.7 The allocator on the ESP32

The same C++ core runs on a Waveshare ESP32-C6-Zero as a WiFi TCP server (`allocator/esp32`,
`results/esp32/summary.md`). On a 10-minute and a 30-minute high-load scenario, with both methods and repeated
runs, the board's `output.csv` is **byte-identical** to the PC's, and every run passes the checker. The board has
no FPU, but its software `double` math follows the same IEEE-754 standard, so all the PC experiments above describe
exactly what the board would decide. It is slower (49 s vs 1.6 s for 30 simulated minutes), which does not matter
because the simulator waits for every reply. A heavy run uses ~35 KB of the ~320 KB free memory, with no leak.

Getting there taught us practical lessons, kept in `docs/00_decisions.md` "Hardware": the board definition's flash
size, Windows path limits, and three settings that cut the WiFi round trip from 133 ms to 18 ms.

## 6.8 Limitations

- **The first building is near saturation at 10 people/min.** With two cars, one of them express, average total times
  of about 5–7 minutes and many full-car events at high load mean demand is close to what the cars can carry. Both methods
  suffer; MarginalCost still helps, but no allocation rule can create capacity.
- **In the first building MarginalCost makes 3–8 % more stops** than NearestCar (by traffic profile, from 3.4 % in
  `uniform` to 7.6 % in `down_peak`; `results/experiments/runs.csv`); in the second it makes 1–5 % fewer (§6.5). It
  minimizes passenger time, not stops; if energy or wear mattered, the cost would need a term for stops.
- **Greedy and final**: each passenger is assigned once, when they call, without knowing future calls (the contract
  does not allow changing an assignment). Groups show the cost of this most clearly.
- **Two buildings.** The results hold for both buildings we tried (§6.5), but both have 23–33 floors and
  2–4 cars; very tall buildings with zoned car groups were not tested. The sensitivity scenarios
  (§6.4) and the ESP32 runs use the first building only.
- **The model is ours.** Boarding times are random, but motion and doors follow the contract's simple model; a real
  elevator has more effects (door re-opening, people who don't board).
- **No sensors are modeled.** The simulator knows each car's exact position, load and door state; it does not
  simulate sensors (vibration, door obstruction, load weighing) or faults, so the allocator never sees a noisy
  reading or a car taken out of service.

## 6.9 Possible improvements

- Look ahead for known patterns: keep a car near the lobby in the morning peak (parking rule).
- Plan groups together: when several calls arrive at the same time, assign them as one decision.
- Weigh waiting more than riding (`α·W + R` with α > 1), since people dislike waiting more than riding.
- A stop term in the cost, if energy matters.
- Taller buildings with zoned car groups, to see how the gain scales.

## 6.10 How to reproduce

```powershell
.\.venv\Scripts\python -m simulator experiment --config config/example.config.json --launch allocator\build\allocator_host.exe
.\.venv\Scripts\python -m simulator experiment --config config/residence.config.json --plan config/experiments_residence.json --out results/experiments_residence --launch allocator\build\allocator_host.exe
```

Builds and other details: `README.md`. Tie tolerance: `results/experiments/tie_tolerance.md`.
ESP32: `results/esp32/summary.md`.
