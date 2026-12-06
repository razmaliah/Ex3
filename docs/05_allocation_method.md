# 5. Allocation Method

How the allocator chooses a car for each request. It refines §1.8 of `docs/01_problem_definition.md`
and is implemented by `MarginalCostStrategy` and `CarModel` in `docs/03_low_level_design.md` (§3.3).
The baseline `NearestCarStrategy` is defined here too, so the two can be compared fairly (testing strategy §4.9).

## 5.1 Idea in one sentence

For every car that can serve the request, **pretend** to add the new passenger, replay that car's future stops,
and see by how much the **sum of total times of all its passengers** grows. Give the passenger to the car where it grows the least.

This is an *insertion-cost* (a.k.a. *estimated time to destination*) heuristic, the usual approach in real
destination-dispatch systems. It is greedy and online: it optimizes each decision given what is known now, never the future.

## 5.2 What the allocator knows

For every car `e` the allocator keeps a `CarModel` (LLD §3.3.4):
- the static `ElevatorSpec` from the config;
- the last reported `floor` and `time_s`, current direction, and sensor values `persons` / `load_kg` (`ElevatorState`);
- its own list of passengers it assigned to `e`: **waiting** (not picked up yet) or **riding**, each with `src`, `dst`, request time.

It does **not** know future requests, the real boarding draws, or which passengers belong together.

## 5.3 Dry run: estimated times of one car

`dryRun(car, now)` replays the car's future, applying the **same rules R1–R5** as the simulator (LLD §3.1),
with deterministic times:

| Item | Estimated as |
|---|---|
| travel between two stops `Δ` floors apart | `travelTime(Δ, v, a)` (trapezoid, problem definition §1.2) — the car is at rest at every stop |
| one stop with `k` passengers in + out | `door_open_s + k · boarding_time_s.mean + door_close_s` |
| start | position = last reported floor, at rest, time = `now` |

```
dryRun(car, now):
    t   ← now
    pos ← car.floor ; dir ← car.direction
    W   ← waiting passengers ; R ← riding passengers
    while W or R not empty:
        f ← next stop from (pos, dir, W, R) by rule R2          # same function as plannedStops()
        t ← t + travelTime(|f − pos|) + door_open_s              # doors fully open now
        out ← {p ∈ R : p.dst = f}
        in  ← {p ∈ W : p.src = f and p.dir is served here (R1/R2)}
        for p in out: dropoffEta[p] ← t
        for p in in:  pickupEta[p]  ← t ; personsAtPickup[p] ← |R| − |out| + (index of p in `in`) + 1
        t ← t + (|out| + |in|) · boarding.mean + door_close_s
        R ← R − out + in ; W ← W − in ; update dir by R2 ; pos ← f
    return pickupEta, dropoffEta, personsAtPickup
```

From the dry run:

$$\text{Cost}(e) = \sum_{p \in \text{passengers}(e)} \big(\text{dropoffEta}_p - t_p\big)$$

where $t_p$ is the request time of $p$. This is exactly the objective of §1.6, restricted to car $e$ and estimated.

**Starting point.** The contract reports only the last floor passed, so the model keeps two estimated times
(LLD §3.3.4): when the doors close at the current stop (`readyTime`, from the number of passengers who moved and the
mean boarding time) and when the car left towards its committed target (`departTime`, R7). A car at rest starts the
dry run at `max(now, readyTime)`; a moving car reaches its target at `max(now, departTime + travelTime)`.
Every new `ElevatorState` corrects the model.

## 5.4 Marginal cost of a request

For request $r = (t_r, s, d)$ and candidate car $e$:

$$\Delta_e(r) = \text{Cost}(e \cup \{r\}) - \text{Cost}(e)$$

Both costs come from two dry runs of the same car (`withPassenger(r)` is a copy, LLD §3.3.4).
Because every passenger's request time is a constant, $\Delta_e$ splits into two parts:

$$\Delta_e(r) = \underbrace{\big(\text{dropoffEta}_r - t_r\big)}_{\text{new passenger's total time}} \;+\; \underbrace{\sum_{p \in e} \big(\text{dropoffEta}'_p - \text{dropoffEta}_p\big)}_{\text{delay caused to passengers already in } e}$$

So the method automatically:
- prefers the car that brings the **new passenger** to the destination soonest;
- avoids a car where one extra stop would **delay many** riders;
- **groups** passengers going between the same floors: if the car already stops at $s$ and $d$, the extra stop costs
  only one `boarding_time` for the others, so $\Delta$ is small — this is the main benefit of destination dispatch.

## 5.5 The decision

```
onRequest(r, now):
    C ← cars that serve both r.src and r.dst                     # contract rule 8, never empty (rule 6)
    for e in C:
        e' ← e.withPassenger(r)
        hasRoom[e] ← personsAtPickup(e', r) ≤ max_persons
                     and personsAtPickup(e', r) · 80 kg ≤ max_weight_kg
                     and (reported persons / load_kg, when available, do not show less room)
        score[e]   ← Cost(e') − Cost(e)
    pool ← {e ∈ C : hasRoom[e]} ; if pool is empty: pool ← C      # problem definition §1.3
    best ← min score over pool
    keep ← {e ∈ pool : score[e] ≤ best + 0.5 s}                  # tolerance, LLD §3.4
    choose min of (pickupEta_r, assigned passengers, config index) over keep
    add r to the chosen car as a waiting passenger                # final (contract §10)
```

**Capacity:** `personsAtPickup` comes from the dry run, i.e. the load **when the car reaches the passenger**, not
the current load. A car that is full now but empties before `src` still has room; a car that is empty now but will
fill up on the way does not. When the sensors report more persons than the model expects (e.g. a passenger who
did not fit), the larger number is used.

## 5.6 Baseline: Nearest Car

The classic rule, used only for comparison. Score = number of floors the car must travel to reach `src` going in
the passenger's direction `dir = sign(dst − src)`:

| Car situation | Score |
|---|---|
| idle | `|floor − src|` |
| moving in `dir` and `src` is still ahead | `|floor − src|` |
| otherwise (moving away, or passing `src` in the wrong direction) | `|floor − turn| + |turn − src|`, where `turn` = the farthest planned stop in the current direction |

Same eligibility (serves both floors), same room filter and the same tie-break order (LLD §3.4; scores are
integers, so only exact ties go to the tie-break). It ignores stop times, the other passengers and the destination.

## 5.7 Worked example

Floors 0–10, two identical cars: `max_speed = 1` floor/s, `acceleration = 0.5` floors/s², `door_open = door_close = 2` s,
`boarding mean = 1` s. Then $v^2/a = 2$, so `travelTime(Δ) = Δ + 2` for `Δ ≥ 2` and `2·sqrt(2Δ)` below it
(`travelTime(1) = 2.83`).

At `t = 0`:
- **Car A** is at floor 2, doors just closed, going up with **4 riders, all to floor 9** (request time 0).
- **Car B** is idle at floor 0, empty.
- **New request** R: `src = 3`, `dst = 9`, at `t = 0`.

**Nearest Car:** A is 1 floor away and going up → score 1; B → score 3. **Chooses A.**

**Marginal cost:**

| | Car A without R | Car A with R | Car B with R |
|---|---|---|---|
| stop at 3 | – | travel 2.83 + doors 2 → pickup **4.83**; board 1 + close 2 → leave 7.83 | travel 5 + doors 2 → pickup **7.00**; board 1 + close 2 → leave 10.00 |
| stop at 9 | travel 9 + doors 2 → **11.00** | travel 8 + doors 2 → **17.83** | travel 8 + doors 2 → **20.00** |
| cost | 4 × 11.00 = 44.00 | 5 × 17.83 = 89.14 | 20.00 |
| Δ | | **45.14** = 17.83 (R) + 4 × 6.83 (delay to riders) | **20.00** (R only; B had no passengers) |

**Marginal cost chooses B.** Passenger R arrives 2.17 s later than with A, but the 4 riders of A arrive 6.83 s
earlier each, so the sum of total times is 25.1 s lower. Nearest Car cannot see this trade-off.

## 5.8 Cost of computing

For one request: for each of the $M$ candidate cars, two dry runs over that car's passengers ($n_e$), with at most
$2n_e$ stops each → $O(\sum_e n_e)$ per request, with $n_e \le$ waiting + `max_persons`. For a building with 8 cars
and ~20 passengers per car that is a few hundred simple steps: microseconds on a PC, well within the ESP32's budget.
Memory is one temporary copy of one car's passenger list at a time.

## 5.9 Known limitations (possible improvements)

| Limitation | Effect | Possible improvement (only if experiments show a need) |
|---|---|---|
| Greedy: ignores future requests | may send the last idle car far away just before a rush | keep one car near the lobby in `up_peak` (parking rule, R3) |
| Final assignment (contract §10) | an early decision can't be fixed | none within the contract |
| Mean boarding time | small errors on stops with many passengers | corrected by `ElevatorState` at every stop |
| Door and departure times are estimates (mean boarding) | small errors right after a stop | corrected by the next `ElevatorState` |
| Waiting and riding time weigh the same | matches the objective (§1.6); passengers may dislike long waits more | cost `α·W + R` with α > 1, compared in experiments |

## 5.10 How it is tested (testing strategy §4)

- `tests/shared/cost_cases.json`: small situations with hand-computed pickup / dropoff ETAs, persons at pickup,
  `Cost` and `Δ` — the example of §5.7 comes first. The C++ `CarModel` must reproduce them from its dry run.
  On the Python side `simulator/tests/test_cost_cases.py` replays every case on the real simulator `Car`
  (boarding `std = 0`) and gets the same numbers, so passing this file means the estimate equals the simulation.
- `tests/shared/stop_order_cases.json`: the dry run's stop order equals the simulator `Car.queue()` (rules R1–R3).
- Scenario `tie_break` and `skip_floor_car` (eligibility), `full_car` (room estimate).
- Sanity test: on a medium `up_peak` run, `MarginalCost` average total time ≤ `NearestCar`.
