#include "alloc/stop_rules.h"

#include <cstdlib>
#include <stdexcept>

#include "alloc/types.h"

namespace alloc {

namespace {

std::optional<int> stopInDirection(int pos, int d, const std::vector<int>& drops, const std::vector<Call>& waiting,
                                   bool atRest) {
    auto ahead = [&](int f) { return (f - pos) * d > 0; };

    // nearest drop-off ahead, or pickup with dir == d ahead (at rest: also at pos)
    std::optional<int> best;
    auto consider = [&](int f) {
        if (!best || std::abs(f - pos) < std::abs(*best - pos)) best = f;
    };
    for (int f : drops)
        if (ahead(f)) consider(f);
    for (const Call& p : waiting)
        if (p.dir() == d && (ahead(p.src) || (atRest && p.src == pos))) consider(p.src);
    if (best) return best;

    // pickups ahead going the other way: the farthest is the turning point
    std::optional<int> far;
    for (const Call& p : waiting)
        if (ahead(p.src) && (!far || std::abs(p.src - pos) > std::abs(*far - pos))) far = p.src;
    return far;
}

}  // namespace

std::optional<NextStop> nextStop(int pos, int d, const std::vector<int>& drops, const std::vector<Call>& waiting,
                                 bool atRest) {
    if (drops.empty() && waiting.empty()) return std::nullopt;

    if (d == 0) {
        for (const Call& p : waiting)
            if (p.src == pos) return NextStop{pos, 0};
        // nearest call floor, tie -> the upper one
        std::optional<int> target;
        auto consider = [&](int f) {
            if (!target) { target = f; return; }
            const int df = std::abs(f - pos), dt = std::abs(*target - pos);
            if (df < dt || (df == dt && f > *target)) target = f;
        };
        for (int f : drops) consider(f);
        for (const Call& p : waiting) consider(p.src);
        d = sign(*target - pos);
    }

    for (int direction : {d, -d}) {
        if (auto f = stopInDirection(pos, direction, drops, waiting, atRest)) return NextStop{*f, direction};
    }
    return std::nullopt;   // only if every call is a drop-off at pos (cannot happen for valid passengers)
}

int departureDir(int f, int arrivalDir, const std::vector<int>& drops, const std::vector<Call>& waiting) {
    bool upHere = false, downHere = false;
    for (const Call& p : waiting) {
        if (p.src != f) continue;
        if (p.dir() > 0) upHere = true;
        if (p.dir() < 0) downHere = true;
    }
    auto hereWith = [&](int dir) { return dir > 0 ? upHere : (dir < 0 ? downHere : false); };

    const int d = arrivalDir;
    if (d != 0) {
        bool ahead = false;
        for (int x : drops) ahead = ahead || (x - f) * d > 0;
        for (const Call& p : waiting) ahead = ahead || (p.src - f) * d > 0;
        if (hereWith(d) || ahead) return d;
        return hereWith(-d) ? -d : 0;
    }
    if (upHere) return 1;
    if (downHere) return -1;
    return drops.empty() ? 0 : sign(drops.front() - f);
}

std::vector<int> plannedStops(int floor, int direction, std::vector<int> drops, std::vector<Call> waiting,
                              std::optional<int> target, std::optional<int> arrivalDir) {
    int f = 0, arr = 0;
    if (target) {
        f = *target;
        if (arrivalDir) {
            arr = *arrivalDir;
        } else {
            arr = sign(*target - floor);
            if (arr == 0) arr = direction;
        }
    } else {
        auto nxt = nextStop(floor, direction, drops, waiting, true);
        if (!nxt) return {};
        f = nxt->floor;
        arr = nxt->arrivalDir;
    }

    std::vector<int> stops;
    constexpr int kMaxStops = 10000;
    for (int i = 0; i < kMaxStops; ++i) {
        stops.push_back(f);
        std::vector<int> left;
        for (int x : drops)
            if (x != f) left.push_back(x);
        drops.swap(left);

        const int dep = departureDir(f, arr, drops, waiting);
        std::vector<Call> stay;
        for (const Call& p : waiting) {
            if (p.src == f && dep != 0 && p.dir() == dep) drops.push_back(p.dst);
            else stay.push_back(p);
        }
        waiting.swap(stay);

        auto nxt = nextStop(f, dep, drops, waiting, true);
        if (!nxt) return stops;
        f = nxt->floor;
        arr = nxt->arrivalDir;
    }
    throw std::logic_error("plannedStops did not finish; the rules loop");
}

}  // namespace alloc
