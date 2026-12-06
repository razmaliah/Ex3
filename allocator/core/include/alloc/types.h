// Contract objects (CONTRACT.md) as plain C++ values. Low-level design §3.3.1.
#pragma once

#include <cstdint>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

namespace alloc {

struct BoardingTime {
    double mean = 1.0;
    double std = 0.0;
    double min = 0.0;
};

struct ElevatorSpec {
    std::string id;
    std::vector<int> floors;          // expanded, sorted, unique
    int initialFloor = 0;
    double maxWeightKg = 0;
    int maxPersons = 0;
    double doorOpenS = 0, doorCloseS = 0;
    double maxSpeed = 1, acceleration = 1;   // floors/s, floors/s²
    BoardingTime boarding;

    bool serves(int floor) const;
};

struct BuildingSpec {
    std::string name;
    std::vector<int> floors;          // expanded, sorted, unique
    std::vector<ElevatorSpec> elevators;
    std::optional<int> lobbyFloor;
};

struct SimulationConfig {
    std::int64_t seed = 0;
    BuildingSpec building;
};

struct Request {
    std::string requestId;
    double timeS = 0;
    int src = 0, dst = 0;
};

struct Response {
    std::string requestId, elevatorId;
};

struct ElevatorState {
    std::string elevatorId;
    double timeS = 0;
    int floor = 0;
    std::vector<int> queue;
    std::optional<int> persons;
    std::optional<double> loadKg;
};

// A message or value that breaks the contract or the protocol. Becomes an "error" reply.
struct ProtocolError : std::runtime_error {
    using std::runtime_error::runtime_error;
};

// Team decision (docs/00_decisions.md): an average passenger weighs 80 kg.
constexpr double kPassengerWeightKg = 80.0;

inline int sign(double x) { return (x > 0) - (x < 0); }

}  // namespace alloc
