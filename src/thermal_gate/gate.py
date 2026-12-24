"""Decides whether heavy work may start, and pauses it while the machine is hot."""
from __future__ import annotations

import time
from dataclasses import dataclass, replace
from enum import IntEnum

from .sensors import Reading, read_all


class Level(IntEnum):
    """Ordered: a higher level is worse."""
    GO = 0            # start more work
    HOLD = 1          # keep what runs, do not scale up
    NO_NEW = 2        # do not start heavy work
    PAUSE = 3         # pause one heavy job
    STOP = 4          # stop heavy work


@dataclass(frozen=True)
class Policy:
    """Limits as (HOLD, NO_NEW, PAUSE, STOP); a level applies at or above its number. None skips that level.

    The defaults come from one gaming laptop. Tune them for yours.
    """
    cpu_temp: tuple = (75, 86, 90, 95)
    gpu_temp: tuple = (None, 81, 84, 88)
    ram_used: tuple = (80, 85, 92, None)
    require: tuple = ("cpu_temp",)  # sensors that must be readable before new work may start

    def __post_init__(self):
        for name in ("cpu_temp", "gpu_temp", "ram_used"):
            limits = getattr(self, name)
            known = [x for x in limits if x is not None]
            if len(limits) != 4 or known != sorted(known):
                raise ValueError(f"{name} needs four ascending limits (or None), got {limits!r}")
        unknown = set(self.require) - {"cpu_temp", "gpu_temp", "ram_used"}
        if unknown:
            raise ValueError(f"unknown sensors in require: {sorted(unknown)}")


@dataclass(frozen=True)
class Decision:
    level: Level
    reasons: tuple
    reading: Reading
    missing: tuple = ()
    blocking: tuple = ()  # sensors that forbid new work, unreadable ones included

    @property
    def may_start(self) -> bool:
        return self.level < Level.NO_NEW

    def as_dict(self) -> dict:
        return {"level": self.level.name, "may_start": self.may_start, "reasons": list(self.reasons),
                "missing": list(self.missing), "blocking": list(self.blocking), "reading": self.reading.as_dict()}


def decide(reading: Reading, policy: Policy = Policy(), margin: float = 0) -> Decision:  # noqa: B008 (frozen)
    """The worst level over all sensors. `margin` lowers every limit (used for hysteresis).

    A required sensor that cannot be read raises the level to NO_NEW: unknown is not the same as cool.
    """
    level, reasons, missing, blocking = Level.GO, [], [], []
    for name in ("cpu_temp", "gpu_temp", "ram_used"):
        value = getattr(reading, name)
        if value is None:
            if name in policy.require:
                missing.append(name)
                blocking.append(name)
                level = max(level, Level.NO_NEW)
                reasons.append(f"{name} is unreadable")
            continue
        hit = None
        for lvl, limit in zip((Level.HOLD, Level.NO_NEW, Level.PAUSE, Level.STOP), getattr(policy, name)):  # noqa: B905
            if limit is not None and value >= limit - margin:
                hit = (lvl, limit - margin)
        if hit:
            level = max(level, hit[0])
            if hit[0] >= Level.NO_NEW:
                blocking.append(name)
            reasons.append(f"{name} {value:g} >= {hit[1]:g} ({hit[0].name})")
    return Decision(level, tuple(reasons), reading, tuple(missing), tuple(blocking))


class StillHot(TimeoutError):
    """The machine did not cool down in time. `decision` holds the last reading."""

    def __init__(self, decision: Decision, waited: float):
        super().__init__(f"still {decision.level.name} after {waited:.0f} s: {'; '.join(decision.reasons)}")
        self.decision = decision
        self.waited = waited


class Gate:
    """`wait()` before each unit of heavy work (a rendered clip, a batch of prompts).

    It returns at once on a cool machine. On a hot one it blocks until every reading is `hysteresis`
    below its NO_NEW limit, so work does not flap around the limit. A sensor that caused the pause must be
    readable again before the pause ends, even if the policy does not require it.
    """

    def __init__(self, policy: Policy | None = None, hysteresis: float = 6, poll: float = 15, read=read_all,
                 sleep=time.sleep, clock=time.monotonic, on_pause=None, on_resume=None):
        if not poll > 0:
            raise ValueError(f"poll must be positive, got {poll!r}")
        self.policy = policy or Policy()
        self.hysteresis, self.poll = hysteresis, poll
        self._read, self._sleep, self._clock = read, sleep, clock
        self._on_pause, self._on_resume = on_pause, on_resume

    def check(self) -> Decision:
        return decide(self._read(), self.policy)

    def wait(self, timeout: float | None = None) -> float:
        """-> seconds waited. Raises StillHot when `timeout` seconds were not enough."""
        if timeout is not None and not timeout >= 0:
            raise ValueError(f"timeout must be 0 or more, got {timeout!r}")
        d = self.check()
        if d.may_start:
            return 0.0
        policy = self.policy
        start = self._clock()
        if self._on_pause:
            self._on_pause(d)
        while not d.may_start:
            waited = self._clock() - start
            if timeout is not None and waited >= timeout:
                raise StillHot(d, waited)
            self._sleep(self.poll if timeout is None else min(self.poll, max(0.01, timeout - waited)))
            policy = replace(policy, require=tuple(sorted({*policy.require, *d.blocking})))
            d = decide(self._read(), policy, margin=self.hysteresis)
        waited = self._clock() - start
        if self._on_resume:
            self._on_resume(d, waited)
        return waited
