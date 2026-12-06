cmake_minimum_required(VERSION 3.16)
project(elevator_allocator LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(MSVC)
    add_compile_options(/W4 /utf-8 /permissive-)
else()
    add_compile_options(-Wall -Wextra -Wpedantic)
endif()

# Portable core: no OS / Arduino headers. Shared by the PC host and the ESP32 firmware.
add_library(alloc_core STATIC
    core/src/motion.cpp
    core/src/stop_rules.cpp
    core/src/car_model.cpp
    core/src/strategy.cpp
    core/src/allocator_core.cpp
    core/src/json_codec.cpp
    core/src/protocol_handler.cpp
)
target_include_directories(alloc_core PUBLIC core/include)
target_include_directories(alloc_core SYSTEM PUBLIC third_party)

# PC host: TCP server that stands in for the ESP32.
add_executable(allocator_host pc_host/main.cpp)
target_link_libraries(allocator_host PRIVATE alloc_core)
if(WIN32)
    target_link_libraries(allocator_host PRIVATE ws2_32)
endif()

# Unit tests (doctest). They also read the shared Python <-> C++ cases in tests/shared/.
enable_testing()
add_executable(allocator_tests
    tests/test_main.cpp
    tests/test_motion.cpp
    tests/test_stop_rules.cpp
    tests/test_cost_cases.cpp
    tests/test_car_model.cpp
    tests/test_allocator_core.cpp
    tests/test_protocol.cpp
)
target_link_libraries(allocator_tests PRIVATE alloc_core)
target_compile_definitions(allocator_tests PRIVATE REPO_ROOT="${CMAKE_CURRENT_SOURCE_DIR}/..")
add_test(NAME allocator_tests COMMAND allocator_tests)
