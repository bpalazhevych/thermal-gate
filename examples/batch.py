"""Render a queue of clips, pausing between clips while the machine is hot.

The work here is a stand-in; replace `render` with your own ffmpeg or inference call.
"""
import time

from thermal_gate import Gate, Policy, StillHot

gate = Gate(Policy(cpu_temp=(75, 86, 90, 95)), poll=15,
            on_pause=lambda d: print("paused:", "; ".join(d.reasons)),
            on_resume=lambda d, s: print(f"resumed after {s:.0f} s"))


def render(name):
    time.sleep(0.1)
    print("rendered", name)


for clip in ("a.mp4", "b.mp4", "c.mp4"):
    try:
        gate.wait(timeout=600)
    except StillHot as exc:
        print("giving up for now:", exc)
        break
    render(clip)
