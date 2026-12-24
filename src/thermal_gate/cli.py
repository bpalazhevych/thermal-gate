"""Command line.

Exit codes: 0 fine, 2 usage error, 3 too hot (or a required sensor is unreadable), 127 command not found,
130 interrupted. `run` returns the exit code of the command it started.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys

from .gate import Gate, Policy, StillHot
from .sensors import process_loads, read_all


def _seconds(text: str) -> float:
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError(f"{text} is not a usable number of seconds")
    return value


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="thermal-gate", description="Hold heavy jobs while the machine is hot")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("read", help="print the current readings")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("top", help="busiest processes by CPU and by GPU (Windows 11)")
    s.add_argument("-n", type=int, default=5)
    for name, text in (("check", "say whether heavy work may start now"), ("wait", "block until it may start"),
                       ("run", "wait until it may start, then run a command")):
        s = sub.add_parser(name, help=text)
        s.add_argument("--require", action="append", choices=["cpu_temp", "gpu_temp", "ram_used"],
                       help="sensor that must be readable (repeatable; default: cpu_temp)")
        s.add_argument("--no-require", action="store_true", help="start even if no sensor can be read")
        if name == "check":
            s.add_argument("--json", action="store_true")
        else:
            s.add_argument("--timeout", type=_seconds, help="give up after this many seconds (exit code 3)")
            s.add_argument("--poll", type=_seconds, default=15, help="seconds between looks (at least 0.1)")
        if name == "run":
            s.add_argument("command", nargs=argparse.REMAINDER, help="-- command and arguments")
    return p


def _show(value, unit):
    return "unreadable" if value is None else f"{value:g}{unit}"


def _top(n) -> int:
    for title, key, rows in zip(("CPU", "GPU"), ("cpu", "gpu"), process_loads()):  # noqa: B905
        print(f"{title}:" + (" unreadable" if rows is None else ""))
        for r in (rows or [])[:n]:
            print(f"  {getattr(r, key):5.1f}%  {r.name} (pid {r.pid})")
    return 0


def _run(command) -> int:
    """Ctrl+C reaches the child too. Wait for it to finish cleanly instead of killing it halfway."""
    child = subprocess.Popen(command)
    while True:
        try:
            return child.wait()
        except KeyboardInterrupt:
            continue


def main(argv=None, read=read_all) -> int:
    try:
        return _main(argv, read)
    except KeyboardInterrupt:
        return 130


def _main(argv, read) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")  # process names may not fit the console code page
    parser = build_parser()
    a = parser.parse_args(argv)
    if a.cmd == "read":
        r = read()
        if a.json:
            print(json.dumps(r.as_dict()))
        else:
            print(f"CPU zone {_show(r.cpu_temp, ' C')}, load {_show(r.cpu_load, '%')}")
            print(f"GPU {_show(r.gpu_temp, ' C')}, load {_show(r.gpu_load, '%')}")
            print(f"RAM {_show(r.ram_used, '%')}")
        return 0
    if a.cmd == "top":
        return _top(a.n)
    policy = Policy(require=() if a.no_require else tuple(a.require or ("cpu_temp",)))
    if a.cmd == "check":
        d = Gate(policy, read=read).check()
        print(json.dumps(d.as_dict()) if a.json else f"{d.level.name}: {'; '.join(d.reasons) or 'all below limits'}")
        return 0 if d.may_start else 3
    command = []
    if a.cmd == "run":
        command = a.command[1:] if a.command[:1] == ["--"] else a.command
        if not command:
            parser.error("run needs a command after --")
        exe = shutil.which(command[0])  # also finds npm.cmd and other scripts on Windows
        if not exe:
            print(f"thermal-gate: command not found: {command[0]}", file=sys.stderr)
            return 127
        command = [exe, *command[1:]]

    def say(text):
        print(f"thermal-gate: {text}", file=sys.stderr, flush=True)

    gate = Gate(policy, poll=max(0.1, a.poll), read=read, on_pause=lambda d: say(f"waiting, {'; '.join(d.reasons)}"),
                on_resume=lambda d, s: say(f"cool enough after {s:.0f} s"))
    try:
        gate.wait(a.timeout)
    except StillHot as exc:
        say(str(exc))
        return 3
    if not command:
        return 0
    try:
        return _run(command)
    except OSError as exc:
        say(f"cannot start {command[0]}: {exc}")
        return 127
