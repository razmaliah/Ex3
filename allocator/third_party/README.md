# Third-party headers (vendored, single file each)

| File | Library | Version | License | Source |
|---|---|---|---|---|
| `ArduinoJson.h` | ArduinoJson | 7.4.2 | MIT | https://github.com/bblanchon/ArduinoJson/releases/tag/v7.4.2 (`ArduinoJson-v7.4.2.h`) |
| `doctest.h` | doctest | 2.4.12 | MIT | https://github.com/doctest/doctest/blob/v2.4.12/doctest/doctest.h |

## Local patch in `ArduinoJson.h`

ArduinoJson stores a decimal with at most 7 significant digits (e.g. `0.3`, `3599.99`) as a `float`, even when
`ARDUINOJSON_USE_DOUBLE` is on. Simulation times would then be off by up to ~1e-4 s, and contract values like
`acceleration_floors_per_s2: 0.3` by ~1e-8, so the allocator would not match the Python simulator exactly.
The patch (search for `Ex3 local patch`) makes the parser always use `double`.
`allocator/tests/test_protocol.cpp` ("numbers are parsed in double precision") fails if the patch is lost,
e.g. after upgrading the header.
