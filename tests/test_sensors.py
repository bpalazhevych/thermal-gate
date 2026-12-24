"""Decoders on recorded shapes, then the real sensors of the machine that runs the tests."""
import contextlib
import ctypes
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from thermal_gate import Reading, _pdh, cli, cpu_zone_temp, nvidia_gpus, process_loads, ram_used, read_all, sensors

WINDOWS = os.name == "nt"
LUID = "luid_0x00000000_0x0000D1B7_phys_0"


class Decoders(unittest.TestCase):
    def test_zones(self):
        self.assertEqual(sensors.zones_to_celsius([("a", 3231.5), ("b", 3331.5)]), 60.0)
        self.assertIsNone(sensors.zones_to_celsius([("stuck", 0.0), ("absurd", 9999.0)]))
        self.assertIsNone(sensors.zones_to_celsius(None))

    def test_nvidia_smi(self):
        rows = sensors.parse_nvidia_smi("NVIDIA A, B, 61, 40, 1024, 4096\nTesla, 70, [N/A], [N/A], 100\n\n")
        self.assertEqual(rows[0], {"name": "NVIDIA A, B", "temp": 61.0, "load": 40.0, "memory_used": 25.0})
        self.assertEqual((rows[1]["temp"], rows[1]["load"], rows[1]["memory_used"]), (70.0, None, None))
        self.assertEqual(sensors.parse_nvidia_smi("NVIDIA-SMI has failed"), [])

    def test_meminfo(self):
        self.assertEqual(sensors.parse_meminfo("MemTotal: 1000 kB\nMemAvailable: 250 kB\n"), 75.0)
        self.assertIsNone(sensors.parse_meminfo("MemTotal: 1000 kB\n"))

    def test_gpu_is_the_busiest_engine_not_a_sum(self):
        e = sensors.decode_gpu([(f"pid_10_{LUID}_eng_0_engtype_3D", 40.0), (f"pid_10_{LUID}_eng_1_engtype_3D", 40.0),
                                (f"pid_11_{LUID}_eng_0_engtype_3D", 30.0), (f"pid_12_{LUID}_eng_4_engtype_Copy", 0.0)])
        self.assertEqual(sensors.busiest_engine([e[10]]), 40.0)
        self.assertEqual(sensors.busiest_engine([e[10], e[11]]), 70.0)
        self.assertEqual(sensors.busiest_engine([e[12]]), 0.0)

    def test_nothing_decoded_is_unreadable_not_idle(self):
        self.assertIsNone(sensors.decode_gpu([("other", 0.0)]))
        self.assertIsNone(sensors.decode_cpu([("_Total", 5.0), ("Idle:0", 90.0)], 8))
        self.assertIsNone(sensors.decode_cpu(None, 8))

    def test_hottest_gpu_counts(self):
        self.assertEqual(sensors._hottest([60, None, 81, 70]), 81)
        self.assertIsNone(sensors._hottest([None]))

    def test_cpu_share_of_the_whole_machine(self):
        self.assertEqual(sensors.decode_cpu([("a b:c:77", 200.0)], 8), {77: ("a b:c", 25.0)})


class FakePdh:
    """Stands in for pdh.dll: fills the caller's buffer like PdhGetFormattedCounterArrayW does."""

    def __init__(self, rows, final=0):
        self.rows, self.final, self.keep = rows, final, []

    def PdhGetFormattedCounterArrayW(self, _counter, _fmt, size, count, buf):
        n = len(self.rows)
        size._obj.value, count._obj.value = max(1, n) * ctypes.sizeof(_pdh._Item), n
        if buf is None:
            return _pdh.MORE_DATA
        for item, (name, status, value) in zip((_pdh._Item * n).from_buffer(buf), self.rows):  # noqa: B905
            text = ctypes.create_unicode_buffer(name)
            self.keep.append(text)  # the real DLL keeps the names inside the caller's buffer
            item.name = ctypes.cast(text, ctypes.c_wchar_p)
            item.value.status, item.value.double = status, value
        return self.final


class Pdh(unittest.TestCase):
    def test_invalid_items_are_dropped(self):
        rows = [("good", 0, 1.5), ("new", 1, 0.0), ("bad", 0xC0000BBA, 99.0)]
        self.assertEqual(_pdh._array(FakePdh(rows), None), [("good", 1.5), ("new", 0.0)])
        self.assertIsNone(_pdh._array(FakePdh([("bad", 0xC0000BBA, 99.0)]), None))

    def test_a_failed_read_is_none_not_zero(self):
        self.assertIsNone(_pdh._array(FakePdh([("x", 0, 1.0)], final=0xC0000BC6), None))

    def test_unknown_counter_does_not_hide_the_others(self):
        good, bad = _pdh.read([sensors.CPU_LOAD, r"\No Such Object(*)\Nothing"], interval=0.1)
        self.assertIsNone(bad)
        self.assertEqual(good is not None, WINDOWS)

    @unittest.skipUnless(WINDOWS, "PDH is Windows-only")
    def test_windows_knows_the_counter_paths(self):
        d, query = _pdh._load(), ctypes.c_void_p()
        self.assertEqual(d.PdhOpenQueryW(None, 0, ctypes.byref(query)), 0)
        self.addCleanup(d.PdhCloseQuery, query)
        for path in (sensors.ZONE, sensors.CPU_LOAD):
            self.assertEqual(d.PdhAddEnglishCounterW(query, path, 0, ctypes.byref(ctypes.c_void_p())), 0, path)


class RealMachine(unittest.TestCase):
    def test_values_are_plausible_or_none(self):
        t = cpu_zone_temp()
        self.assertTrue(t is None or 5 < t < 120, t)
        for g in nvidia_gpus():
            self.assertTrue(g["temp"] is None or 5 < g["temp"] < 120, g)
        r = read_all()
        self.assertIsInstance(r, Reading)
        json.dumps(r.as_dict())

    @unittest.skipUnless(WINDOWS or sys.platform == "linux", "RAM is read on Windows and Linux")
    def test_ram(self):
        self.assertTrue(0 < ram_used() <= 100)

    @unittest.skipUnless(WINDOWS, "PDH is Windows-only")
    def test_a_busy_child_shows_up_under_its_pid(self):
        if process_loads(0.1)[0] is None:
            self.skipTest("no 'Process V2' counters on this Windows version")
        code = "import os,time; print(os.getpid(), flush=True); t=time.time()\nwhile time.time()-t<20: pass"
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        try:
            pid = int(p.stdout.readline())  # a venv launcher starts the real interpreter as its child
            time.sleep(0.3)
            by_cpu, _gpu = process_loads(1.0)
            share = {x.pid: x.cpu for x in by_cpu}.get(pid, 0)
            self.assertGreater(share, 30 / (os.cpu_count() or 1))
            self.assertEqual([x.cpu for x in by_cpu], sorted((x.cpu for x in by_cpu), reverse=True))
        finally:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            p.wait()
            p.stdout.close()


class Cli(unittest.TestCase):
    def cli(self, *argv):
        return subprocess.run([sys.executable, "-m", "thermal_gate", *argv], capture_output=True, text=True, timeout=60)

    def test_read_json(self):
        self.assertIn("cpu_temp", json.loads(self.cli("read", "--json").stdout))

    def inside(self, temp, *argv):
        """The CLI in this process, with a chosen temperature."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = cli.main(list(argv), read=lambda: Reading(cpu_temp=temp))
        return rc, err.getvalue()

    def test_run_starts_the_command_when_cool_and_only_then(self):
        with tempfile.TemporaryDirectory() as tmp:
            mark = Path(tmp) / "ran"
            code = f"open({str(mark)!r}, 'w').close(); raise SystemExit(7)"
            rc, err = self.inside(97, "run", "--timeout", "0", "--", sys.executable, "-c", code)
            self.assertEqual((rc, mark.exists()), (3, False))
            self.assertIn("cpu_temp 97", err)
            rc, _err = self.inside(50, "run", "--", sys.executable, "-c", code)
            self.assertEqual((rc, mark.exists()), (7, True))

    def test_missing_command_is_reported_before_waiting(self):
        rc, err = self.inside(97, "run", "--", "no-such-command-here")
        self.assertEqual(rc, 127)
        self.assertIn("not found", err)

    @unittest.skipUnless(WINDOWS, "batch files are Windows-only")
    def test_batch_files_on_path_can_be_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "mytool.cmd").write_text("@exit /b 5\n", encoding="ascii")
            old = os.environ["PATH"]
            os.environ["PATH"] = tmp + os.pathsep + old
            try:
                self.assertEqual(self.inside(50, "run", "--", "mytool")[0], 5)
            finally:
                os.environ["PATH"] = old

    def test_usage_errors(self):
        self.assertEqual(self.cli("run").returncode, 2)
        self.assertEqual(self.cli("wait", "--timeout", "nan").returncode, 2)

    def test_check_matches_its_exit_code(self):
        r = self.cli("check", "--json")
        self.assertEqual(r.returncode, 0 if json.loads(r.stdout)["may_start"] else 3)


if __name__ == "__main__":
    unittest.main()
