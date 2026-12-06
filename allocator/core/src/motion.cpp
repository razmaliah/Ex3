#include "alloc/motion.h"

#include <algorithm>
#include <cmath>

namespace alloc {

bool ElevatorSpec::serves(int floor) const {
    return std::binary_search(floors.begin(), floors.end(), floor);
}

double travelTime(double distanceFloors, double vMax, double accel) {
    const double d = std::fabs(distanceFloors);
    if (d == 0) return 0.0;
    if (d >= vMax * vMax / accel) return d / vMax + vMax / accel;   // reaches max speed
    return 2.0 * std::sqrt(d / accel);                              // triangular profile
}

double travelTime(const ElevatorSpec& spec, int from, int to) {
    return travelTime(static_cast<double>(to - from), spec.maxSpeed, spec.acceleration);
}

}  // namespace alloc
