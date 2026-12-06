# 1. Optimization Problem Definition

All names and units follow the class contract (`CONTRACT.md`). Team choices that the contract leaves open are in `docs/00_decisions.md`.

## 1.0 The problem in short

**In words.** A building has several elevators. Passengers arrive over time; each one enters a destination floor
at the hall panel (Destination Dispatch). The moment a request arrives, the system must assign it to one elevator,
and the assignment is final. The future requests are unknown. Choose the assignments so that passengers reach their
destination as fast as possible on average, i.e. minimize the time from the call until arrival at the destination.

**Formally.** (symbols are defined in §1.1–§1.7)

- **Given:** the floors $F$; the cars $E$ with their parameters $F_e, f_e^0, C_e, K_e, v_e, a_e, t^{open}_e, t^{close}_e, b_e$ (§1.1);
  the motion and stop model (§1.2); a stream of requests $r_i = (t_i, s_i, d_i)$, $i = 1..n$, revealed online in order of $t_i$.
- **Decide:** for each request, at time $t_i$, a car $a_i \in E_i^{ok}$ (§1.3).
- **Minimize:** the sum of total times (§1.6)
  $$\min_{a_1,\dots,a_n} \sum_{i=1}^{n} T_i = \sum_{i=1}^{n} \big(A_i - t_i\big)$$
  where $A_i$ is the time passenger $i$ arrives at $d_i$ (`DROPOFF`), which depends on all the assignments.
- **Subject to:** floors served, capacity, assignment, causality, physics, the car movement rules and the online
  condition (§1.7).

This is an **online** problem: $a_i$ may use only what is known at $t_i$ (requests with $t_j \le t_i$ and the cars'
current state). The allocator does not choose the stop order; the cars follow fixed rules (§1.7, item 6). Section 1.8
explains why it is solved with a heuristic.

## 1.1 Setting

**Building**
- A set of floors $F \subset \mathbb{Z}$ (`building.floors`). Negative floors are basements, 0 is ground.
- An optional main entrance floor $L \in F$ (`metadata.lobby_floor`).
- Elevators (cars) $E = \{e_1, \dots, e_M\}$, $M \ge 1$ (`building.elevators`).

**Static parameters per car $e$** (each car has its own values)
| Symbol | Contract key | Meaning |
|---|---|---|
| $F_e \subseteq F$ | `floors` | floors where car $e$ stops (a car may skip floors) |
| $f_e^0 \in F_e$ | `initial_floor` | floor at $t=0$, idle, doors closed |
| $C_e$ | `max_persons` | max passengers |
| $K_e$ | `max_weight_kg` | max load in kg |
| $v_e$ | `max_speed_floors_per_s` | max speed (floors/s) |
| $a_e$ | `acceleration_floors_per_s2` | acceleration = deceleration (floors/s²) |
| $t^{open}_e,\ t^{close}_e$ | `door_open_s`, `door_close_s` | door times (s) |
| $b_e \sim \max(\text{min},\ \mathcal N(\text{mean}, \text{std}^2))$ | `boarding_time_s` | time for one passenger to enter (same for exit), drawn from `seed` |

Average passenger weight is assumed $w = 80$ kg.

**Requests (Destination Dispatch)**
Every passenger generates one request (`Request`)
$$r_i = (t_i,\ s_i,\ d_i), \qquad s_i, d_i \in F,\ \ s_i \neq d_i$$
- $t_i$ – `time_s`, seconds since simulation start
- $s_i$ – `src`, $d_i$ – `dst`

A group of $k$ people is $k$ separate requests.

## 1.2 Motion and stop model

Travel between floors uses a trapezoidal speed profile (accelerate to $v_e$, cruise, decelerate).
Travel time over a distance of $\Delta$ floors, starting and ending at rest:

$$
\text{travel}_e(\Delta) =
\begin{cases}
\dfrac{\Delta}{v_e} + \dfrac{v_e}{a_e} & \text{if } \Delta \ge \dfrac{v_e^2}{a_e} \quad \text{(reaches max speed)}\\[2ex]
2\sqrt{\dfrac{\Delta}{a_e}} & \text{otherwise}
\end{cases}
$$

Time of one stop where $n_{in}$ passengers enter and $n_{out}$ exit:

$$\text{stop}_e = t^{open}_e + \sum_{j=1}^{n_{in}+n_{out}} b_{e,j} + t^{close}_e$$

## 1.3 Decision variable

When request $r_i$ arrives, the system must immediately choose a car:
$$a_i \in E_i^{ok}$$

where the **eligible cars** are those that serve both floors and are expected to have room for the passenger:
$$E_i^{ok} = \{\, e \in E \;:\; s_i \in F_e,\ d_i \in F_e,\ \hat n_e(P_i) + 1 \le C_e,\ \hat k_e(P_i) + w \le K_e \,\}$$

$\hat n_e(P_i)$ and $\hat k_e(P_i)$ are the estimated number of passengers and load in car $e$ at the moment it would pick up passenger $i$ (estimated from the allocator's internal model, corrected by `ElevatorState.persons` / `load_kg` when reported).
If no car has room, the allocator picks among cars that serve both floors (the passenger may have to wait for another round).

The assignment is **final** (`Response`), and the decision is **online**: at time $t_i$ only requests with $t_j \le t_i$ are known.

## 1.4 State known to the allocator

The allocator keeps an internal model of every car $e$, updated by its own decisions and corrected by `ElevatorState` reports:
- `floor` – current floor (last floor passed while moving)
- `queue` – ordered list of planned stops (empty = idle)
- `persons`, `load_kg` – sensor readings, when available
- the passengers it assigned to $e$: waiting (not picked up yet) and on board

## 1.5 Times measured per passenger

Following the contract's `output.csv` events:
- $t_i$ – `ASSIGN` time (= request time)
- $P_i$ – `PICKUP` time: doors open at $s_i$ and the passenger enters
- $A_i$ – `DROPOFF` time: doors open at $d_i$

$$W_i = P_i - t_i \quad\text{(waiting time)}$$
$$R_i = A_i - P_i \quad\text{(ride time)}$$
$$T_i = A_i - t_i = W_i + R_i \quad\text{(total time)}$$

If a passenger could not board a full car and re-requested, $t_i$ is the time of their **first** request.

## 1.6 Objective function

The assignment defines waiting time as *"the time between calling an elevator and getting to the destination"*, i.e. the total time $T_i$ (`DROPOFF − ASSIGN` in the contract). For $n$ requests in a run:

$$\min_{a_1,\dots,a_n} \ \sum_{i=1}^{n} T_i \;=\; \sum_{i=1}^{n} (A_i - t_i)$$

Equivalent to minimizing the average total time $\bar T$.

Secondary metrics (reported, not optimized directly, used to detect unfair solutions):
- average and max waiting time $\bar W$, $\max W_i$
- average ride time $\bar R$
- 95th percentile of $T_i$
- number of passengers who found their car full
- number of stops per car

## 1.7 Constraints

1. **Floors**: car $e$ stops only at floors in $F_e$; $a_i$ must serve both $s_i$ and $d_i$ (contract rule 8).
2. **Capacity**: at all times passengers in $e \le C_e$ and load $\le K_e$. A passenger who doesn't fit stays on the floor and re-requests.
3. **Assignment**: passenger $i$ boards only car $a_i$, only at $s_i$, and exits only at $d_i$.
4. **Causality**: $P_i \ge t_i$ and $A_i > P_i$.
5. **Physics**: travel and stop times follow §1.2.
6. **Car movement rules (collective control)**: a car keeps its direction while it has stops ahead in that direction and reverses only when none are left. A passenger boards only if the car will go towards $d_i$ next (or the car is idle). A moving car does not change its target: it stops at the floor it set off for, and calls that appear on the way are served from there. The full rules R1–R7 are in `docs/03_low_level_design.md` §3.1.
7. **Online**: $a_i$ depends only on information known at time $t_i$.

## 1.8 Why a heuristic is needed

Even the offline version (all requests known in advance) is a hard combinatorial problem (similar to dial-a-ride / vehicle routing).
In the online case the future is unknown, so the exact optimum cannot be computed when deciding.
We therefore use an **online decision rule** and evaluate it by simulation against a simple baseline.

General form of the rule (detailed in step 5, allocation method):

$$a_i = \arg\min_{e \in E_i^{ok}} \Big[\, \text{Cost}\big(e \text{ with } r_i\big) - \text{Cost}\big(e \text{ without } r_i\big) \Big]$$

$\text{Cost}(e)$ is the estimated sum of remaining total times of all passengers assigned to $e$, computed with the motion and stop model of §1.2.
In words: choose the car whose total cost grows the least when the new passenger is added. This counts both the new passenger's time and the delay caused to passengers already assigned to that car.

## 1.9 Assumptions

- Passengers enter the correct destination and board the assigned car (no cancellations, no no-shows).
- Average passenger weight is 80 kg.
- Requests are processed in order of `time_s`; equal times are processed by `request_id` (contract §11).
- The allocator's estimates (boarding times, load) may differ from reality; `ElevatorState` reports correct them.
