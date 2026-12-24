# Test results

Measured on 23 December 2026. Local runs used one laptop: Windows 11, GTX 1650, 16 GB RAM.

| Check | Result |
|---|---|
| pytest, Python 3.14.10 | 35 passed |
| pytest, Python 3.10.22 | 35 passed |
| Deliberately broken copies (mutation check) | 9 of 9 noticed by the tests |
| ruff | clean |
| GitHub Actions, Windows, Python 3.10 and 3.14 | 35 passed |
| GitHub Actions, Ubuntu, Python 3.10 and 3.14 | 32 passed, 3 skipped (Windows only) |
| GitHub Actions, macOS, Python 3.10 and 3.14 | 31 passed, 4 skipped |

A real CPU zone was read on this one laptop only. The GitHub machines confirm that the code runs and handles missing
sensors; they say nothing about other laptops.
