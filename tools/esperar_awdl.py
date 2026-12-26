"""Espera acotada a que cierren sockets AWDL antes de pedir sudo."""

import argparse
import math
import subprocess
import sys
import time

SS_FILTER = "( sport = :8771 or dport = :8771 or dev = awdl0 )"
SS_COMMAND = ("ss", "-Htan6", SS_FILTER)
SS_TIMEOUT = 2.0
DEFAULT_TIMEOUT = 30.0
DEFAULT_INTERVAL = 0.5

ACTIVE_STATES = frozenset({"ESTAB", "SYN-SENT", "SYN-RECV"})
CLOSING_STATES = frozenset({
    "FIN-WAIT-1", "FIN-WAIT-2", "CLOSE-WAIT", "LAST-ACK", "CLOSING",
})
IDLE_STATES = frozenset({"LISTEN", "TIME-WAIT", "CLOSE"})
KNOWN_STATES = ACTIVE_STATES | CLOSING_STATES | IDLE_STATES


class SSFailure(RuntimeError):
    pass


class ActiveTransfer(RuntimeError):
    pass


class UnknownState(ValueError):
    pass


class WaitExpired(TimeoutError):
    pass


def parse_states(output):
    if not isinstance(output, str):
        raise SSFailure("salida de ss inválida")
    states = []
    for number, line in enumerate(output.splitlines(), 1):
        fields = line.split()
        if not fields:
            continue
        state = fields[0]
        if state not in KNOWN_STATES:
            raise UnknownState(f"estado ss desconocido en línea {number}: {state!r}")
        states.append(state)
    return tuple(states)


def pending_states(output):
    states = parse_states(output)
    active = tuple(sorted(set(states) & ACTIVE_STATES))
    if active:
        raise ActiveTransfer("transferencia activa: " + ", ".join(active))
    return tuple(sorted(set(states) & CLOSING_STATES))


def read_ss():
    try:
        proc = subprocess.run(
            SS_COMMAND,
            capture_output=True,
            text=True,
            timeout=SS_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SSFailure("tiempo agotado al ejecutar ss") from exc
    except OSError as exc:
        raise SSFailure(f"no se pudo ejecutar ss: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip()
        message = f"ss devolvió {proc.returncode}"
        if detail:
            message += f": {detail}"
        raise SSFailure(message)
    if not isinstance(proc.stdout, str):
        raise SSFailure("salida de ss inválida")
    return proc.stdout


def wait_idle(timeout=DEFAULT_TIMEOUT, interval=DEFAULT_INTERVAL, *,
              observe=None, clock=None, sleep=None, notify=None):
    if not math.isfinite(timeout) or timeout < 0:
        raise ValueError("plazo inválido")
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("intervalo inválido")
    observe = read_ss if observe is None else observe
    clock = time.monotonic if clock is None else clock
    sleep = time.sleep if sleep is None else sleep
    deadline = clock() + timeout
    previous = None
    while True:
        closing = pending_states(observe())
        if not closing:
            return
        if notify is not None and closing != previous:
            notify(closing)
        previous = closing
        now = clock()
        if now >= deadline:
            raise WaitExpired("plazo agotado con sockets en cierre: " + ", ".join(closing))
        sleep(min(interval, max(0.0, deadline - now)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-t", "--timeout", "--plazo", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("-i", "--interval", "--intervalo", type=float, default=DEFAULT_INTERVAL)
    args = parser.parse_args(argv)

    def notify(closing):
        print("Esperando cierre de sockets AWDL: " + ", ".join(closing),
              file=sys.stderr, flush=True)

    try:
        wait_idle(args.timeout, args.interval, notify=notify)
    except ActiveTransfer as exc:
        print(f"ABORTA: {exc}", file=sys.stderr)
        return 1
    except UnknownState as exc:
        print(f"ABORTA: {exc}", file=sys.stderr)
        return 1
    except SSFailure as exc:
        print(f"ABORTA: fallo de ss: {exc}", file=sys.stderr)
        return 2
    except WaitExpired as exc:
        print(f"ABORTA: {exc}", file=sys.stderr)
        return 3
    except ValueError as exc:
        print(f"ABORTA: {exc}", file=sys.stderr)
        return 2
    print("AWDL en reposo.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
