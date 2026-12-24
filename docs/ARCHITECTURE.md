# Architecture

```
cli.py ── gate.py (Policy, decide, Gate) ── sensors.py ──┬── _pdh.py ── pdh.dll      CPU zone, CPU load, processes
                                                         ├── nvidia-smi              GPU
                                                         └── GlobalMemoryStatusEx    RAM
```

- `_pdh.py` wraps the Performance Data Helper with explicit argument types, on its own library handle. Counter paths use
  the English names, so the code does not depend on the Windows display language.
- `sensors.py` turns raw rows into values. The decoders are pure functions and have their own tests.
- `gate.py` contains the rules. `decide()` is pure; `Gate` adds waiting. Reader, clock and sleep can be injected.

## Counters

| Value | Counter |
|---|---|
| CPU zone | `\Thermal Zone Information(*)\High Precision Temperature`, tenths of a kelvin |
| CPU load | `\Processor(_Total)\% Processor Time` |
| CPU per process | `\Process V2(*)\% Processor Time`, instances named `name:pid` |
| GPU per process | `\GPU Engine(*)\Utilization Percentage` |

Zones outside 5 to 120 °C are dropped, because some firmware reports constants. The hottest remaining zone counts.

## GPU load per process

A process can use several GPU engines, for example 3D and video decode. Adding them up can exceed 100 %. The library
reports the busiest single engine, which is what Task Manager shows.

## Waiting

`Gate.wait()` compares the first reading with the plain limits. While it waits, it subtracts the hysteresis from every
limit. The sensors that caused the pause count as required until it ends, so a sensor that stops answering does not end
the pause.

`nvidia-smi` is started by full path. A bare name would let Windows pick up a program of that name from the current
directory.
