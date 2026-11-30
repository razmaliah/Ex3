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

## Working together (two people, two Claude sessions)
- Always `git pull` before starting work.
- Work on a short-lived branch per task (e.g. `feature/request-generator`), not directly on `main`.
- Commit small and often; push the branch and open a PR to merge into `main`.
- Before starting a task, check open branches/PRs so two people do not change the same files at once.
- Record design decisions in `docs/` so the other person's Claude sees them too.
