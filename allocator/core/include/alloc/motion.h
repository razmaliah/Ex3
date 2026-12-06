// Trapezoidal motion (problem definition §1.2). Mirrors simulator/motion.py, keep both in sync.
#pragma once

#include "alloc/types.h"

namespace alloc {

// Time to travel `distanceFloors` floors, starting and ending at rest.
double travelTime(double distanceFloors, double vMax, double accel);

double travelTime(const ElevatorSpec& spec, int from, int to);

}  // namespace alloc
