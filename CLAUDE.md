# Ex3 – Smart Elevator Allocation System

Course: Introduction to Software Engineering (OOP/OOD), Ariel University.
Team: Raz and Shirel. Both work on all parts together; each may run Claude Code in parallel on their own machine.

## Assignment summary
Design and implement an end-to-end smart elevator system with Destination Dispatch:
passengers enter a destination floor in advance, and the system assigns an elevator in real time (online)
to minimize total time (from the call until arrival at the destination).

Deliverables (ToDo items from the assignment):
1. Repo
2. Formal definition of the optimization problem
3. High-level design (simulator on PC + allocation on ESP32)
4. Low-level design (classes, public methods, parameters)
5. Allocation method
6. Simulation parameters as JSON
7. Time-based request list (time, src, target) + auto-generator driven by the JSON
8. Full building simulation + GUI
9. Testing strategy
10. Simulator output: same format as the request list, plus the allocation and a line per stop (with elevator ID)
11. Allocation running on ESP32, talking to the PC simulator over WiFi/BLE
12. Short conclusions / results write-up

## Key files (read before working)
- `CONTRACT.md` – class JSON contract, approved by the lecturer. **Never modify it**; all components must follow it exactly.
- `config/elevator-contract.schema.json`, `config/example.config.json` – machine-readable copies from the contract.
- `docs/00_decisions.md` – team decisions (tech stack, rules the contract leaves open). Keep it updated.
- `docs/01_problem_definition.md` – formal optimization problem.
- `docs/02_high_level_design.md` – components, protocol, repo layout.
- `docs/03_low_level_design.md` – classes, public methods, parameters; shared car behaviour rules (§3.1).
- `docs/04_testing_strategy.md` – how everything is tested.
- `docs/05_allocation_method.md` – the allocation algorithm (marginal cost) and the Nearest Car baseline.
- `docs/06_results.md` – results and conclusions (step 12). Update it if experiments are re-run or the method changes.
- `docs/07_requirements.md` – requirements (SRS), each traced to its code and tests. Update it when a requirement,
  a module or a test it names changes.

## Tech stack (summary, details in docs/00_decisions.md)
- Python: simulator, request generator, GUI (pygame + matplotlib).
- C++: allocation algorithm, portable core + PC host (TCP) + ESP32 wrapper (board: Waveshare ESP32-C6-Zero, since 2026-12-07; experiments still run on the PC host).
- Docs and code in English.

## Testing (details in docs/04_testing_strategy.md)
- Every new module comes with its tests in the same PR; merge only when all tests pass.
- Python: `pytest`, tests in `simulator/tests/`. Run: `.\.venv\Scripts\python -m pytest`.
- CI: `.github/workflows/tests.yml` runs the Python tests on every PR. When adding the first C++ code, add a C++ job too.
- Randomness only through a seeded RNG; no wall-clock time or sleeps in tests; compare floats with a tolerance.
- Scenario tests with known answers use `boarding_time_s.std = 0` so times are exact.
- Shared Python ↔ C++ test data goes in `tests/shared/` (motion, stop order, cost); both suites must read it.
- Any `output.csv` must pass the invariant checker (§4.5) – run it at the end of integration tests and experiments.

## Documentation (same PR as the code)
- Every PR that adds or changes a command or a user-visible feature also updates `README.md` (how to run it).
  The README is the user guide: setup, then generate → run → analyze, with one working example per command.
- Every PR that implements a module marks it `(implemented)` in the `docs/03_low_level_design.md` tree and makes
  its section match the real signatures. If the design changed while coding, fix the doc in the same PR.
- A new team decision (or a changed one) goes into `docs/00_decisions.md` in the same PR.
- Shared rules that both Python and C++ must follow (car behaviour, cost model) are changed only together with
  `tests/shared/` data, and the PR description says so explicitly, so the other side can follow.

## Working together (two people, two Claude sessions)
- Always `git pull` before starting work.
- Work on a short-lived branch per task (e.g. `feature/request-generator`), not directly on `main`.
- Commit small and often; push the branch and open a PR to merge into `main`.
- Before starting a task, check open branches/PRs so two people do not change the same files at once.
- Before pushing, `git fetch` and check whether the other person pushed to the same branches; if so, merge first.
- Record design decisions in `docs/` so the other person's Claude sees them too.
- **Stacked branches**: when a task needs code that is still in an open PR, branch from that PR's branch, and start
  the PR description with "Built on `<branch>`; merge that PR first". Merge stacked PRs in order, oldest first.
  Keep stacks short: prefer getting PRs reviewed and merged over stacking more than 2–3 deep.
- **Conflicts**: merge `main` into your branch (`git merge origin/main`) and resolve there. Do not rebase or
  force-push branches that are already pushed: the other person may have them checked out.
- PR descriptions are for the other person: what changed, what they must check or decide, and anything that
  affects their side (e.g. new dependencies to install, rules the C++ side must implement).
