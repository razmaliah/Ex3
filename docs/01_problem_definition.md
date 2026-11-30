# 1. Optimization Problem Definition

## 1.1 Setting

**Building**
- Floors $F = \{0, 1, \dots, N-1\}$ (floor 0 = lobby).
- Elevators (cars) $E = \{1, \dots, M\}$.

**Physical parameters per car** (values come from the simulation JSON, see step 6)
| Symbol | Meaning |
|---|---|
| $C$ | capacity (max passengers) |
| $\tau$ | travel time between two adjacent floors (seconds) |
| $t_{door}$ | time to open + close doors at a stop |
| $t_{board}$ | time per passenger to enter or exit |

**Requests (Destination Dispatch)**
Every passenger generates exactly one request
$$r_i = (t_i,\ s_i,\ d_i), \qquad s_i \neq d_i$$
- $t_i$ – time the destination was entered on the keypad
- $s_i$ – source floor
- $d_i$ – destination floor

A group of $k$ people is $k$ separate requests (same $t, s, d$).

## 1.2 Decision variable

When request $r_i$ arrives, the system must immediately choose a car:
$$a_i \in E$$

The passenger is told which car to take, so the assignment is **final** (no reassignment later).
The decision is **online**: at time $t_i$ the system knows only requests with $t_j \le t_i$, never future ones.

## 1.3 State of a car at time $t$

The allocation decision may use the current state of every car $e$:
- $p_e(t)$ – current position (may be between floors)
- $dir_e(t) \in \{\text{UP}, \text{DOWN}, \text{IDLE}\}$
- $door_e(t) \in \{\text{OPEN}, \text{CLOSED}, \text{MOVING}\}$
- $Onboard_e(t)$ – passengers in the car (each with a destination)
- $Waiting_e(t)$ – passengers assigned to $e$ who were not yet picked up
- $Stops_e(t)$ – ordered list of planned stops

## 1.4 Times measured per passenger

For passenger $i$:
- $P_i$ – pickup time (boards the car at $s_i$)
- $A_i$ – arrival time (exits at $d_i$)

$$W_i = P_i - t_i \quad\text{(waiting time)}$$
$$R_i = A_i - P_i \quad\text{(ride time)}$$
$$T_i = A_i - t_i = W_i + R_i \quad\text{(total / journey time)}$$

## 1.5 Objective function

The assignment defines waiting time as *"the time between calling an elevator and getting to the destination"*,
i.e. the **total journey time** $T_i$. For $n$ requests in a simulation run:

$$\min_{a_1,\dots,a_n} \ \sum_{i=1}^{n} T_i \;=\; \sum_{i=1}^{n} (A_i - t_i)$$

Equivalent to minimizing the average journey time $\bar T = \frac{1}{n}\sum T_i$.

Secondary metrics reported (not optimized directly, but used to detect unfair solutions):
- average and max waiting time $\bar W$, $\max W_i$
- average ride time $\bar R$
- 95th percentile of $T_i$
- number of stops per car, distance traveled (energy proxy)

## 1.6 Constraints

1. **Capacity**: at any time $|Onboard_e(t)| \le C$. A passenger who can't fit keeps waiting for the same car.
2. **Assignment**: passenger $i$ boards only car $a_i$, and only at $s_i$; exits only at $d_i$.
3. **Causality**: $P_i \ge t_i$ and $A_i > P_i$.
4. **Physics**: a car moves one floor per $\tau$ seconds; every stop costs at least $t_{door}$ plus boarding/exiting time.
5. **Direction rule (collective control)**: a car keeps its direction while it has stops ahead in that direction; it reverses only when none are left. A passenger boards only if the car is going in the passenger's direction (or the car is idle).
6. **Online**: $a_i$ depends only on information known at time $t_i$.

## 1.7 Why a heuristic is needed

Even the offline version (all requests known in advance) is a hard combinatorial problem (similar to dial-a-ride / vehicle routing).
In the online case the future is unknown, so the exact optimum cannot be computed when deciding.
We therefore use an **online decision rule** and evaluate it by simulation, comparing to a simple baseline.

The general form of the rule (detailed in step 5, allocation method):

$$a_i = \arg\min_{e \in E} \Big[\, \text{Cost}\big(e \text{ with } r_i\big) - \text{Cost}\big(e \text{ without } r_i\big) \Big]$$

where $\text{Cost}(e)$ is the estimated sum of remaining journey times of all passengers already assigned to $e$.
In words: choose the car whose total cost increases the least when the new passenger is added.
This accounts both for the new passenger's time and for the delay caused to passengers already assigned to that car.

## 1.8 Assumptions

- Passengers always enter the correct destination and board the assigned car (no cancellations, no no-shows).
- All cars are identical and serve all floors.
- At time 0 all cars are idle at the lobby (configurable).
- Travel time is constant per floor (acceleration is ignored, or included in $\tau$).
- Requests are processed in order of $t_i$; simultaneous requests are processed one by one.

## 1.9 Open points to agree on (with the class)

- Exact JSON parameter names and units (step 6).
- Whether to include acceleration/deceleration in the physical model.
- Whether to allow reassignment before pickup (we currently say no).
