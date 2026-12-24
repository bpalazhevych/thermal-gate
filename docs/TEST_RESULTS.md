# Test results

Measured on 23 December 2026 on one laptop: Windows 11, GTX 1650, 16 GB RAM.

| Check | Result |
|---|---|
| pytest, Python 3.14.10 | 35 passed |
| pytest, Python 3.10.22 | 35 passed |
| Deliberately broken copies (mutation check) | 9 of 9 noticed by the tests |
| ruff | clean |
| Linux and macOS | not run yet; CI runs them after publication |

Sensor tests ran on this one laptop only. Other hardware is untested.
