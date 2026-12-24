# thermal-gate

Reads laptop temperatures on Windows **without admin rights or a driver**, and holds heavy jobs while the machine is hot.
Python standard library only.

Status: alpha (0.1.0). Tested on one laptop so far. Reports from other machines are the most useful contribution.

## The problem

Local LLM inference, video rendering and test suites can push a laptop into thermal throttling. On Linux a script can read
`/sys/class/thermal`. On Windows, `psutil` has no temperature support, and tools that read the CPU package sensor need
admin rights and a kernel driver.

Windows does publish the firmware's ACPI thermal zones as performance counters that a normal user can read.
`thermal-gate` reads those, adds GPU temperature from `nvidia-smi` and memory use, and answers one question: may the next
heavy job start?

## Check your machine first

```
pip install git+https://github.com/bpalazhevych/thermal-gate
thermal-gate read
```

Output on the development laptop (GTX 1650, Windows 11), under load:

```
CPU zone 76.1 C, load 100%
GPU 60 C, load 85%
RAM 79%
```

If the first value is `unreadable`, your firmware exposes no usable thermal zone. Compare the number with a tool such as
HWiNFO before you rely on it: some boards report a zone that is far from the CPU, or one that never changes.

## Use

```
thermal-gate check
thermal-gate run --timeout 900 -- ffmpeg -i in.mp4 out.mp4
thermal-gate top
```

`check` exits with 0 when heavy work may start and with 3 when it may not. `top` lists the busiest processes by CPU and
GPU (Windows 11).

`run` waits until the machine is cool enough, then starts the command and returns its exit code. It does not pause a
command that is already running.

In a queue, call the gate between units of work:

```python
from thermal_gate import Gate, Policy, StillHot

gate = Gate(Policy(cpu_temp=(75, 86, 90, 95)), poll=15)
for clip in clips:
    gate.wait(timeout=600)      # returns at once when cool; raises StillHot after 10 minutes
    render(clip)
```

## Levels

| Level | Meaning | CPU zone °C | GPU °C | RAM % |
|---|---|---|---|---|
| `GO` | start more work | | | |
| `HOLD` | keep what runs, do not scale up | 75 | | 80 |
| `NO_NEW` | do not start heavy work | 86 | 81 | 85 |
| `PAUSE` | pause one heavy job | 90 | 84 | 92 |
| `STOP` | stop heavy work | 95 | 88 | |

The worst sensor decides. The default numbers come from one gaming laptop, so set your own. After a pause, work resumes
only 6 °C (and 6 % RAM) below the `NO_NEW` limit, so jobs do not flap around it.

## Unreadable is not cool

Every value that could not be read is `None`, never `0`. If a required sensor is missing, the gate answers `NO_NEW`. By
default only the CPU zone is required. Change that with `Policy(require=("gpu_temp",))` or `--require gpu_temp`. With
`--no-require` jobs start even when nothing can be read. A sensor that caused a pause must be readable again before the
pause ends.

## Platforms

| | CPU zone | GPU | RAM | per-process load |
|---|---|---|---|---|
| Windows 11 | yes | NVIDIA | yes | yes |
| Windows 10 | expected, untested | NVIDIA | yes | GPU only, untested |
| Linux | no (`--require gpu_temp`) | NVIDIA, untested | yes | no |
| macOS | no | no | no | no |

## Limits

- The ACPI zone is close to the CPU temperature on the test laptop. It is not the package sensor.
- This is a scheduling helper. It does not replace the protection built into your hardware and does not control fans.

## Where it comes from

Extracted from JARVIS, a private automation project that renders video and runs local models on the same laptop. The code
was written with Claude Code; an earlier private version was reviewed with OpenAI Codex.

## Alternatives

[LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) reads far more sensors and is the
better choice if you can run it elevated. [nvitop](https://github.com/XuehaiPan/nvitop) and
[gpustat](https://github.com/wookayin/gpustat) are better GPU monitors.
[heatgate](https://pypi.org/project/heatgate/) throttles by CPU load instead of temperature.

## Documentation

[Architecture](docs/ARCHITECTURE.md) · [Test results](docs/TEST_RESULTS.md) · [Roadmap](ROADMAP.md) ·
[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md)

MIT licence.
