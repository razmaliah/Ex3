# Sensitivity to the tie tolerance (`kTieToleranceS`)

MarginalCost only, same plan and requests as `summary.md` (20 scenarios x 5 seeds, 1800 s). The host was built
three times with `kTieToleranceS` = 0, 0.5 (the value in the code) and 2 s; nothing else changed. NearestCar is
not affected: its score is an integer distance, so only exact ties go to the tie-break (LLD §3.4).

Average total time per passenger in seconds (mean over 5 seeds). The change columns compare each seed with the
0.5 s run on the same requests: positive = passengers arrive sooner; `b/w` = seeds better / worse (the rest are equal).

| scenario | tol 0 | tol 0.5 | tol 2 | 0 vs 0.5 | 2 vs 0.5 |
|---|---|---|---|---|---|
| uniform-low | 73.1 | 72.9 | 72.9 | -0.3 % (0/1) | +0.0 % (0/0) |
| uniform-medium | 145.8 | 145.8 | 145.8 | +0.0 % (0/0) | -0.0 % (0/1) |
| uniform-high | 359.9 | 359.9 | 359.9 | +0.0 % (0/0) | +0.0 % (0/0) |
| up_peak-low | 61.7 | 62.4 | 61.7 | +1.1 % (1/0) | +1.1 % (2/0) |
| up_peak-medium | 100.8 | 100.8 | 100.8 | +0.0 % (0/0) | +0.0 % (0/0) |
| up_peak-high | 292.3 | 292.3 | 292.3 | +0.0 % (0/0) | +0.0 % (0/0) |
| down_peak-low | 65.1 | 65.1 | 65.0 | +0.0 % (0/0) | +0.2 % (1/0) |
| down_peak-medium | 105.1 | 104.8 | 104.9 | -0.3 % (0/1) | -0.1 % (0/1) |
| down_peak-high | 321.4 | 321.4 | 320.5 | +0.0 % (0/0) | +0.3 % (1/0) |
| lunch-low | 56.1 | 56.1 | 56.3 | +0.0 % (0/0) | -0.3 % (1/3) |
| lunch-medium | 95.5 | 95.5 | 95.7 | +0.0 % (0/0) | -0.3 % (0/1) |
| lunch-high | 199.5 | 199.5 | 199.5 | +0.0 % (0/0) | +0.0 % (0/0) |
| mixed-low | 58.5 | 58.5 | 58.7 | +0.0 % (0/0) | -0.4 % (2/2) |
| mixed-medium | 100.1 | 100.1 | 100.1 | +0.0 % (0/0) | +0.1 % (1/0) |
| mixed-high | 264.1 | 264.1 | 264.1 | +0.0 % (0/0) | +0.0 % (0/0) |
| up_peak-medium-lobby0.6 | 111.4 | 111.4 | 113.7 | +0.0 % (0/0) | -2.3 % (0/2) |
| up_peak-medium-lobby0.95 | 98.9 | 98.9 | 98.9 | +0.0 % (0/0) | +0.0 % (0/0) |
| up_peak-medium-parking0 | 66.2 | 66.4 | 67.4 | +0.4 % (1/1) | -1.7 % (1/3) |
| up_peak-medium-parking0.6 | 153.2 | 153.2 | 153.2 | +0.0 % (0/0) | +0.0 % (0/0) |
| up_peak-medium-groups | 144.1 | 144.0 | 144.5 | -0.0 % (0/1) | -0.3 % (0/1) |

Over all 100 seeds:

- **0 s vs 0.5 s**: mean change +0.05 %, better in 2, worse in 4, equal in 94 seeds.
- **2 s vs 0.5 s**: mean change -0.19 %, better in 9, worse in 14, equal in 77 seeds.
- Invariant checker: all runs pass.

**Conclusion.** The result is not sensitive to this parameter, so we keep 0.5 s. With 0 almost no decision
changes (scores are continuous, so near-ties are rare). With 2 s slightly more decisions go to the tie-break,
which prefers the earliest pickup of the new passenger over the lowest total cost, and the average gets a little
worse. MarginalCost beats NearestCar with every value.

**How to reproduce.** Change `kTieToleranceS` in `allocator/core/include/alloc/allocator_core.h` in a copy of
`allocator/`, build it, and run `python -m simulator experiment ... --launch <that host>` with a copy of
`config/experiments.json` whose `strategies` is `["marginal"]`.
