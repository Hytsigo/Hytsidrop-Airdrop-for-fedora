import contextlib
import io
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import esperar_awdl as awdl

LISTEN = "LISTEN 0 128 [fe80::1]%awdl0:8771 [::]:*"
FIN2 = "FIN-WAIT-2 0 0 [fe80::1]%awdl0:39230 [fe80::2]:8770"
ESTAB = "ESTAB 0 0 [fe80::1]%awdl0:8771 [fe80::2]:50000"
TIME_WAIT = "TIME-WAIT 0 0 [fe80::1]%awdl0:39230 [fe80::2]:8770"


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def sequence(*values):
    pending = iter(values)

    def observe():
        value = next(pending)
        if isinstance(value, BaseException):
            raise value
        return value

    return observe


class ReadSS(unittest.TestCase):
    def test_exact_read_only_query_without_shell(self):
        self.assertEqual(
            awdl.SS_COMMAND,
            ("ss", "-Htan6", "( sport = :8771 or dport = :8771 or dev = awdl0 )"),
        )
        proc = SimpleNamespace(returncode=0, stdout=LISTEN + "\n", stderr="")
        with patch("esperar_awdl.subprocess.run", return_value=proc) as run:
            self.assertEqual(awdl.read_ss(), LISTEN + "\n")
        args, kwargs = run.call_args
        self.assertEqual(args, (awdl.SS_COMMAND,))
        self.assertNotIn("-K", args[0])
        self.assertFalse(kwargs.get("shell", False))
        self.assertFalse(kwargs["check"])
        self.assertEqual(kwargs["timeout"], awdl.SS_TIMEOUT)

    def test_nonzero_and_invalid_output_abort(self):
        cases = [
            (SimpleNamespace(returncode=2, stdout="", stderr="filtro inválido"),
             "ss devolvió 2: filtro inválido"),
            (SimpleNamespace(returncode=1, stdout="", stderr=None), "ss devolvió 1"),
            (SimpleNamespace(returncode=0, stdout=None, stderr=""), "salida de ss inválida"),
        ]
        for proc, message in cases:
            with self.subTest(message=message):
                with patch("esperar_awdl.subprocess.run", return_value=proc):
                    with self.assertRaisesRegex(awdl.SSFailure, message):
                        awdl.read_ss()

    def test_execution_errors_abort(self):
        errors = [
            OSError("ss ausente"),
            subprocess.TimeoutExpired(awdl.SS_COMMAND, awdl.SS_TIMEOUT),
        ]
        for error in errors:
            with self.subTest(error=type(error).__name__):
                with patch("esperar_awdl.subprocess.run", side_effect=error):
                    with self.assertRaises(awdl.SSFailure):
                        awdl.read_ss()


class States(unittest.TestCase):
    def test_empty_and_idle_states(self):
        self.assertEqual(awdl.parse_states(""), ())
        self.assertEqual(awdl.parse_states("\n   \n" + LISTEN + "\n" + TIME_WAIT + "\n"),
                         ("LISTEN", "TIME-WAIT"))
        self.assertEqual(awdl.pending_states(LISTEN + "\n" + TIME_WAIT + "\n"), ())

    def test_each_closing_state_waits_but_each_active_state_aborts(self):
        for state in awdl.CLOSING_STATES:
            with self.subTest(state=state):
                line = f"{state} 0 0 [fe80::1]%awdl0:1 [fe80::2]:8771"
                self.assertEqual(awdl.pending_states(line), (state,))
        for state in awdl.ACTIVE_STATES:
            with self.subTest(state=state):
                line = f"{state} 0 0 [fe80::1]%awdl0:1 [fe80::2]:8771"
                with self.assertRaisesRegex(awdl.ActiveTransfer, state):
                    awdl.pending_states(line)

    def test_mixed_rows_validate_every_state(self):
        self.assertEqual(awdl.pending_states(LISTEN + "\n" + FIN2 + "\n"), ("FIN-WAIT-2",))
        with self.assertRaises(awdl.ActiveTransfer):
            awdl.pending_states(FIN2 + "\n" + ESTAB + "\n")
        with self.assertRaises(awdl.UnknownState):
            awdl.pending_states(LISTEN + "\nRARO 0 0 [fe80::1]:1 [fe80::2]:2\n")
        with self.assertRaises(ValueError):
            awdl.parse_states("BANANA 0 0 x y")


class Wait(unittest.TestCase):
    def test_immediate_idle_does_not_sleep(self):
        clock = Clock()
        notified = []
        awdl.wait_idle(2, 0.5, observe=sequence(LISTEN + "\n"), clock=clock,
                       sleep=clock.sleep, notify=notified.append)
        self.assertEqual(clock.sleeps, [])
        self.assertEqual(notified, [])

    def test_waits_for_fin_wait_2_to_close(self):
        clock = Clock()
        notified = []
        awdl.wait_idle(3, 0.5, observe=sequence(FIN2 + "\n" + LISTEN + "\n", LISTEN + "\n"),
                       clock=clock, sleep=clock.sleep, notify=notified.append)
        self.assertEqual(clock.sleeps, [0.5])
        self.assertEqual(notified, [("FIN-WAIT-2",)])

    def test_deadline_is_bounded_and_uses_exact_remaining_time(self):
        clock = Clock()
        seen = []

        def observe():
            seen.append(clock.now)
            return FIN2 + "\n"

        with self.assertRaises(awdl.WaitExpired):
            awdl.wait_idle(1.25, 0.5, observe=observe, clock=clock, sleep=clock.sleep)
        self.assertEqual(seen, [0.0, 0.5, 1.0, 1.25])
        self.assertEqual(clock.sleeps, [0.5, 0.5, 0.25])
        self.assertLessEqual(sum(clock.sleeps), 1.25)

    def test_zero_deadline_fails_after_one_observation(self):
        clock = Clock()
        with self.assertRaises(awdl.WaitExpired):
            awdl.wait_idle(0, 0.5, observe=sequence(FIN2), clock=clock, sleep=clock.sleep)
        self.assertEqual(clock.sleeps, [])

    def test_large_interval_is_clamped_to_deadline(self):
        clock = Clock()
        with self.assertRaises(awdl.WaitExpired):
            awdl.wait_idle(2, 60, observe=sequence(FIN2, FIN2),
                           clock=clock, sleep=clock.sleep)
        self.assertEqual(clock.sleeps, [2.0])

    def test_active_transfer_aborts_without_sleep(self):
        clock = Clock()
        with self.assertRaises(awdl.ActiveTransfer):
            awdl.wait_idle(5, 0.5, observe=sequence(ESTAB), clock=clock, sleep=clock.sleep)
        self.assertEqual(clock.sleeps, [])

    def test_active_transfer_emerging_during_wait_aborts(self):
        clock = Clock()
        with self.assertRaises(awdl.ActiveTransfer):
            awdl.wait_idle(5, 0.5, observe=sequence(FIN2, ESTAB),
                           clock=clock, sleep=clock.sleep)
        self.assertEqual(clock.sleeps, [0.5])

    def test_ss_failure_during_wait_aborts_immediately(self):
        clock = Clock()
        with self.assertRaises(awdl.SSFailure):
            awdl.wait_idle(5, 0.5, observe=sequence(FIN2, awdl.SSFailure("fallo")),
                           clock=clock, sleep=clock.sleep)
        self.assertEqual(clock.sleeps, [0.5])

    def test_unknown_state_during_wait_aborts(self):
        clock = Clock()
        with self.assertRaises(awdl.UnknownState):
            awdl.wait_idle(5, 0.5, observe=sequence("ESTABLISHED 0 0 x y"),
                           clock=clock, sleep=clock.sleep)
        self.assertEqual(clock.sleeps, [])

    def test_notify_only_when_closing_set_changes(self):
        clock = Clock()
        notified = []
        awdl.wait_idle(
            5, 0.5,
            observe=sequence(FIN2, FIN2, FIN2 + "\n" + TIME_WAIT, LISTEN),
            clock=clock, sleep=clock.sleep, notify=notified.append,
        )
        self.assertEqual(notified, [("FIN-WAIT-2",)])
        self.assertEqual(clock.sleeps, [0.5, 0.5, 0.5])

    def test_invalid_parameters_abort_before_observation(self):
        for timeout, interval in [(-1, 0.5), (float("nan"), 0.5),
                                  (1, 0), (1, -0.5), (1, float("inf")),
                                  (float("inf"), 0.5)]:
            with self.subTest(timeout=timeout, interval=interval):
                with patch("esperar_awdl.read_ss") as read:
                    with self.assertRaises(ValueError):
                        awdl.wait_idle(timeout, interval)
                    read.assert_not_called()


class Cli(unittest.TestCase):
    def run_cli(self, arguments):
        output, error = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            code = awdl.main(arguments)
        return code, output.getvalue(), error.getvalue()

    def test_idle_success(self):
        with patch("esperar_awdl.read_ss", return_value=LISTEN + "\n"):
            code, output, error = self.run_cli([])
        self.assertEqual(code, 0)
        self.assertIn("AWDL en reposo.", output)
        self.assertEqual(error, "")

    def test_active_and_unknown_abort(self):
        for line, expected in [(ESTAB, 1), ("RARO 0 0 x y", 1)]:
            with self.subTest(line=line):
                with patch("esperar_awdl.read_ss", return_value=line):
                    code, _, error = self.run_cli([])
                self.assertEqual(code, expected)
                self.assertIn("ABORTA", error)

    def test_ss_failure_aborts(self):
        with patch("esperar_awdl.read_ss", side_effect=awdl.SSFailure("sin ss")):
            code, _, error = self.run_cli([])
        self.assertEqual(code, 2)
        self.assertIn("fallo de ss", error)

    def test_closing_socket_exhausts_deadline(self):
        with patch("esperar_awdl.read_ss", return_value=FIN2 + "\n"):
            code, _, error = self.run_cli(["--plazo", "0", "--intervalo", "0.5"])
        self.assertEqual(code, 3)
        self.assertIn("plazo agotado", error)

    def test_negative_deadline_rejected(self):
        with patch("esperar_awdl.read_ss") as read:
            code, _, error = self.run_cli(["--timeout", "-1"])
            read.assert_not_called()
        self.assertEqual(code, 2)
        self.assertIn("plazo inválido", error)


if __name__ == "__main__":
    unittest.main()
