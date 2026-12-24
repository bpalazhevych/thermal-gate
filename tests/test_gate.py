"""Decision rules and pausing. Readings and time are injected; no sensor is needed."""
import unittest

from thermal_gate import Gate, Level, Policy, Reading, StillHot, decide

COOL = Reading(cpu_temp=55, gpu_temp=50, ram_used=40)


class Machine:
    """A scripted machine: one reading per look, the last one repeats; sleeping moves the clock."""

    def __init__(self, *cpu):
        self.cpu, self.looks, self.t = list(cpu), 0, 0.0

    def read(self):
        temp = self.cpu[min(self.looks, len(self.cpu) - 1)]
        self.looks += 1
        return Reading(cpu_temp=temp, gpu_temp=50, ram_used=40)

    def sleep(self, s):
        self.t += s

    def gate(self, **kw):
        return Gate(read=self.read, sleep=self.sleep, clock=lambda: self.t, **kw)


class Decide(unittest.TestCase):
    def test_every_boundary(self):
        for temp, level in ((74.9, "GO"), (75, "HOLD"), (85.9, "HOLD"), (86, "NO_NEW"), (90, "PAUSE"), (95, "STOP")):
            d = decide(Reading(cpu_temp=temp, gpu_temp=50, ram_used=40))
            self.assertEqual(d.level.name, level, temp)
            self.assertEqual(d.may_start, level in ("GO", "HOLD"))

    def test_worst_sensor_wins(self):
        d = decide(Reading(cpu_temp=76, gpu_temp=50, ram_used=93))
        self.assertEqual(d.level, Level.PAUSE)
        self.assertEqual(len(d.reasons), 2)

    def test_full_memory_blocks_a_cool_machine(self):
        self.assertFalse(decide(Reading(cpu_temp=50, gpu_temp=50, ram_used=86)).may_start)

    def test_unreadable_required_sensor_is_not_cool(self):
        d = decide(Reading(gpu_temp=50, ram_used=40))
        self.assertEqual((d.level, d.missing), (Level.NO_NEW, ("cpu_temp",)))
        self.assertTrue(decide(Reading(gpu_temp=50), Policy(require=())).may_start)

    def test_missing_sensor_never_lowers_a_worse_level(self):
        self.assertEqual(decide(Reading(gpu_temp=99)).level, Level.STOP)

    def test_optional_sensor_may_be_absent(self):
        self.assertTrue(decide(Reading(cpu_temp=50)).may_start)

    def test_a_skipped_limit_does_not_apply(self):
        self.assertEqual(decide(Reading(cpu_temp=50, gpu_temp=80)).level, Level.GO)

    def test_bad_policies(self):
        for kw in ({"cpu_temp": (90, 80, 95, 99)}, {"gpu_temp": (1, 2)}, {"require": ("fan",)}):
            with self.assertRaises(ValueError):
                Policy(**kw)


class Wait(unittest.TestCase):
    def test_cool_machine_never_sleeps(self):
        m = Machine(60)
        self.assertEqual(m.gate().wait(), 0.0)
        self.assertEqual((m.looks, m.t), (1, 0.0))

    def test_hysteresis(self):
        m = Machine(91, 85, 81, 80, 79)  # NO_NEW starts at 86, so work resumes below 80
        seen = []
        g = m.gate(poll=10, on_pause=lambda d: seen.append(d.level.name), on_resume=lambda d, s: seen.append(s))
        self.assertEqual(g.wait(), 40.0)
        self.assertEqual(seen, ["PAUSE", 40.0])

    def test_sensor_lost_while_hot_does_not_resume(self):
        m = Machine(92, None, None, 70)
        self.assertEqual(m.gate(poll=10).wait(), 30.0)

    def test_the_sensor_that_caused_the_pause_must_come_back(self):
        """The default policy does not require the GPU, but losing a hot GPU sensor is not cooling down."""
        looks = [Reading(cpu_temp=50, gpu_temp=t) for t in (92, None, None, 60)]
        m = Machine(0)
        g = Gate(read=lambda: looks.pop(0), sleep=m.sleep, clock=lambda: m.t, poll=10)
        self.assertEqual(g.wait(), 30.0)

    def test_bad_numbers(self):
        for poll in (0, -1, float("nan")):
            with self.assertRaises(ValueError):
                Gate(poll=poll)
        for timeout in (-1, float("nan")):
            with self.assertRaises(ValueError):
                Machine(97).gate().wait(timeout=timeout)

    def test_timeout(self):
        m = Machine(97)
        with self.assertRaises(StillHot) as cm:
            m.gate(poll=10).wait(timeout=25)
        self.assertEqual((cm.exception.decision.level, cm.exception.waited), (Level.STOP, 25.0))
        self.assertIn("cpu_temp 97", str(cm.exception))

    def test_zero_timeout_is_a_single_look(self):
        m = Machine(97)
        with self.assertRaises(StillHot):
            m.gate().wait(timeout=0)
        self.assertEqual(m.t, 0.0)


if __name__ == "__main__":
    unittest.main()
