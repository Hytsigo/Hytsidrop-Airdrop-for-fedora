import errno
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
from urllib.error import URLError

import awdl_compacto as compact
import par_ensayo_ba as ba


CERT = b"certificado original"
PIN = ba.fingerprint(CERT)
ADDR = "fe80::1234"
MAC = "02:11:22:33:44:55"
OTHER = "02:11:22:33:44:56"
LOCAL = "02:11:22:33:44:00"
IDENTITY = {"links": {"awdl0": {"index": 42, "mac": LOCAL},
                      "mon0": {"mac": LOCAL}}, "phy": "/test/phy1"}
SELECTION = {"address": ADDR, "port": 8770, "pin": PIN, "mac": MAC, "identity": IDENTITY}


def discovery(addr, cert=CERT, name="iPhone"):
    return ((addr + "%awdl0", 8770), cert, name)


def mif(mac, **changes):
    return {"mac": mac, "current_channel": 149, "last_seen_ms_ago": 10,
            "station_mif_age_ms": 25, "station_mif": {
                "frequency_mhz": 5745, "awdl_ht": [0, 0, 111, 0, 31, 255, 255, 0, 0]},
            **changes}


class PeerSelection(unittest.TestCase):
    def test_pin_requires_complete_sha256_and_name_must_be_present(self):
        for bad in (PIN[:-1], PIN.upper(), "g" * 64):
            with self.assertRaises(ValueError):
                ba.pin_format(bad)
        with self.assertRaises(ValueError):
            ba.discovered([discovery(ADDR)], name="No anunciado")

    def test_name_only_bootstraps_and_certificate_survives_address_change(self):
        _, pin = ba.discovered([discovery("fe80::1")], name="iPhone")
        actual, _ = ba.discovered([
            discovery("fe80::1", b"otro certificado"),
            discovery(ADDR, name="nombre cambiado"),
        ], pin=pin)
        self.assertEqual(actual, (ADDR, 8770))
        with self.assertRaises(ValueError):
            ba.discovered([discovery(ADDR, b"otro certificado")], pin=pin)

    def test_ambiguity_and_nonlocal_endpoints_rejected(self):
        with self.assertRaises(ValueError):
            ba.discovered([discovery(ADDR), discovery("fe80::2", b"otro")], name="iPhone")
        with self.assertRaises(ValueError):
            ba.discovered([discovery(ADDR), discovery("fe80::2")], pin=PIN)
        for ip in ("2001:db8::1%awdl0", "fe80::1%wlo1", "192.0.2.1"):
            with self.subTest(ip=ip), self.assertRaises(ValueError):
                ba.discovered([((ip, 8770), CERT, "iPhone")], pin=PIN)

    def test_neighbor_must_match_scope_and_be_usable(self):
        row = {"dst": ADDR, "dev": "awdl0", "lladdr": MAC, "state": ["PERMANENT"]}
        self.assertEqual(ba.neighbor_mac([row], ADDR, LOCAL), MAC)
        self.assertIsNone(ba.neighbor_mac([row, row], ADDR, LOCAL))
        for changes in ({"dev": "wlo1"}, {"state": ["FAILED"]}, {"state": ["STALE"]},
                        {"dst": "fe80::2"},
                        {"lladdr": LOCAL}, {"lladdr": "33:33:00:00:00:01"},
                        {"lladdr": "00:25:00:ff:94:73"}):
            with self.subTest(changes=changes):
                self.assertIsNone(ba.neighbor_mac([{**row, **changes}], ADDR, LOCAL))

    def test_verify_ignores_other_recent_peers_and_rejects_neighbor_rotation(self):
        with (patch.object(ba, "interface_identity", return_value=IDENTITY),
              patch.object(ba, "neighbor", side_effect=[MAC, MAC, MAC, OTHER]),
              patch.object(ba, "tls_fingerprint", return_value=PIN) as tls,
              patch.object(ba, "peer_rows", return_value=[mif(OTHER), mif(MAC)])):
            self.assertEqual(ba.verify(ADDR, 8770, PIN, IDENTITY), MAC)
            tls.assert_called_once_with(ADDR, 8770, 42)
            with self.assertRaisesRegex(ValueError, "cambió la asociación"):
                ba.verify(ADDR, 8770, PIN, IDENTITY)

    def test_verify_never_falls_back_to_matching_radio_evidence(self):
        with (patch.object(ba, "interface_identity", return_value=IDENTITY),
              patch.object(ba, "neighbor", return_value=MAC),
              patch.object(ba, "tls_fingerprint", return_value=ba.fingerprint(b"otro")),
              patch.object(ba, "peer_rows", return_value=[mif(MAC)]) as rows):
            with self.assertRaisesRegex(ValueError, "certificado TLS"):
                ba.verify(ADDR, 8770, PIN, IDENTITY)
            rows.assert_not_called()

    def test_verify_distinguishes_refused_peer_from_refused_local_peers_api(self):
        refused = ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
        with (patch.object(ba, "interface_identity", return_value=IDENTITY),
              patch.object(ba, "neighbor", return_value=MAC),
              patch.object(ba, "tls_fingerprint", side_effect=refused) as tls,
              patch.object(ba, "peer_rows", side_effect=URLError(refused)) as rows):
            with self.assertRaises(ConnectionRefusedError):
                ba.revalidate(SELECTION)
            rows.assert_not_called()
            tls.side_effect = None
            tls.return_value = PIN
            with self.assertRaisesRegex(ValueError, "/peers local.*Connection refused"):
                ba.revalidate(SELECTION)

    def test_recent_valid_mif_required_for_exact_mac(self):
        for changes in ({"station_mif_age_ms": 2000}, {"last_seen_ms_ago": -1},
                        {"station_mif_age_ms": True},
                        {"station_mif": {"frequency_mhz": 5220}},
                        {"station_mif": {"frequency_mhz": 5745, "awdl_ht": [0] * 9}}):
            with self.subTest(changes=changes):
                self.assertFalse(ba.fresh_mif([mif(MAC, **changes), mif(OTHER)], MAC))
        self.assertTrue(ba.fresh_mif([mif(MAC, current_channel=44, station_mif_age_ms=1999)], MAC))
        self.assertFalse(ba.fresh_mif([mif(MAC), mif(MAC)], MAC))

    def test_guard_prevents_both_kernel_writes_if_live_state_or_capture_changes(self):
        changed = {**IDENTITY, "links": {**IDENTITY["links"], "awdl0": {"index": 43, "mac": LOCAL}}}
        args = SimpleNamespace(simular_obligatorias=False, minimo_kernel=True, vincular=True,
                               require_ht40_mcs7=False)
        ev = compact.Evidence(bytes.fromhex(MAC.replace(":", "")), bytes.fromhex(LOCAL.replace(":", "")))
        ev.ht = bytes(mif(MAC)["station_mif"]["awdl_ht"])
        ev.seen.update(mif=100, qos=100, addba=100)
        cases = (
            (changed, [MAC, MAC], PIN, [mif(MAC)], 101),
            (IDENTITY, [OTHER, OTHER], PIN, [mif(OTHER)], 101),
            (IDENTITY, [MAC, OTHER], PIN, [mif(MAC)], 101),
            (IDENTITY, [MAC, MAC], "different", [mif(MAC)], 101),
            (IDENTITY, [MAC, MAC], PIN, [mif(MAC), mif(MAC)], 101),
            (IDENTITY, [MAC, MAC], PIN, [mif(MAC)], 102),
        )
        for ident, neighbors, pin, rows, now in cases:
            with (self.subTest(identity=ident, neighbors=neighbors, pin=pin, rows=rows, now=now),
                  patch.object(ba, "interface_identity", side_effect=[IDENTITY, ident]),
                  patch.object(ba, "neighbor", side_effect=neighbors),
                  patch.object(ba, "tls_fingerprint", return_value=pin),
                  patch.object(ba, "peer_rows", return_value=rows),
                  patch.object(compact.time, "time", return_value=now),
                  patch.object(compact, "bind_once") as bind,
                  patch.object(compact, "register") as register):
                with self.assertRaises(ValueError):
                    compact.apply_registration("path", "parameter", "binding", ev, args, SELECTION)
                bind.assert_not_called()
                register.assert_not_called()
        with (patch.object(ba, "interface_identity", return_value=IDENTITY),
              patch.object(ba, "neighbor", return_value=MAC),
              patch.object(ba, "tls_fingerprint", return_value=PIN) as tls,
              patch.object(ba, "peer_rows", return_value=[mif(MAC)]),
              patch.object(compact.time, "time", return_value=101),
              patch.object(compact, "bind_once") as bind, patch.object(compact, "register") as register):
            compact.apply_registration("path", "parameter", "binding", ev, args, SELECTION)
            tls.assert_called_once_with(ADDR, 8770, 42)
            bind.assert_called_once_with("parameter", "binding", True)
            register.assert_called_once_with("path", ev.request(101, kernel_minimum=True))

    def test_window_ignores_untrusted_uid_and_retries_after_missing_mif(self):
        server = MagicMock()
        clients = [MagicMock() for _ in range(4)]
        server.__enter__.return_value = server
        server.accept.side_effect = [(conn, None) for conn in clients]
        for conn in clients:
            conn.recv.return_value = b'["fe80::1234", 8770]'
        clients[1].recv.return_value = b"x" * 257
        with (patch.object(ba.socket, "socket", return_value=server),
              patch.object(ba, "uid_of", side_effect=[9000, 1000, 1000, 1000]),
              patch.object(ba, "interface_identity", return_value=IDENTITY),
              patch.object(ba, "verify", side_effect=[ValueError("sin MIF"), MAC]) as verify,
              patch.object(ba.sys, "stderr")):
            self.assertEqual(ba.listen("1" * 32, 1000, PIN, LOCAL), SELECTION)
        clients[0].recv.assert_not_called()
        clients[1].send.assert_called_once_with(b"REINTENTA")
        clients[2].send.assert_called_once_with(b"REINTENTA")
        clients[3].send.assert_called_once_with(b"OK")
        self.assertEqual(verify.call_count, 2)

    def test_deadline_is_not_extended_by_retries(self):
        server = MagicMock()
        server.__enter__.return_value = server
        with (patch.object(ba.socket, "socket", return_value=server),
              patch.object(ba, "interface_identity", return_value=IDENTITY),
              patch.object(ba.time, "monotonic", side_effect=[10, 10 + ba.WINDOW]),
              patch.object(ba.sys, "stderr")):
            with self.assertRaisesRegex(ValueError, "ventana agotada"):
                ba.listen("1" * 32, 1000, PIN, LOCAL)
        server.accept.assert_not_called()

    def test_discovery_refuses_root_before_loading_desktop_send(self):
        with patch.object(ba.os, "getuid", return_value=0):
            with self.assertRaisesRegex(ValueError, "sin sudo"):
                ba.local_find()

    def test_registration_stops_if_invocation_changes(self):
        wake = MagicMock()
        wake.poll.return_value = None
        conn = MagicMock()
        conn.connect.side_effect = ConnectionRefusedError()
        with (patch.object(ba.socket, 'socket') as sock,
              patch.object(ba.socket, 'if_nametoindex', return_value=3),
              patch.object(ba, 'current_invocation', return_value='2' * 32)):
            sock.return_value.__enter__.return_value = conn
            with self.assertRaisesRegex(RuntimeError, 'terminó durante el alta'):
                ba.wait_registration('1' * 32, wake, ('fe80::1234', 8770), PIN)
        conn.sendall.assert_not_called()

    def test_manual_session_reports_status_without_granting_upload(self):
        server, status, upload = MagicMock(), MagicMock(), MagicMock()
        server.__enter__.return_value = server
        server.accept.side_effect = [(status, None), (upload, None), TimeoutError()]
        status.recv.return_value = b'estado'
        upload.recv.return_value = ba.alta_request(PIN, False)
        with (patch.object(ba.socket, 'socket', return_value=server),
              patch.object(ba, 'uid_of', return_value=1000),
              patch.object(ba.time, 'sleep'), patch('builtins.print')):
            ba.serve_alta('1' * 32, 1000, SELECTION, manual=True)
        status.sendall.assert_called_once_with(b'MANUAL')
        upload.sendall.assert_not_called()

    def exercise_alta(self, *, outcome, revalidation_error=None, expire_on_revalidation=False):
        server = MagicMock()
        server.__enter__.return_value = server
        first, retry = [ba.alta_request(PIN, flag) for flag in (False, True)]
        foreign, early, wrong_pin, wrong_sample, client, duplicate, again, third = clients = [
            MagicMock() for _ in range(8)]
        status = MagicMock()
        status.recv.return_value = b'estado'
        clients.insert(1, status)
        server.accept.side_effect = [*((c, None) for c in clients), TimeoutError()]
        early.recv.return_value = retry
        wrong_pin.recv.return_value = ba.alta_request("0" * 64, False)
        wrong_sample.recv.return_value = first.replace(ba.SAMPLE_PIN.encode(), b"0" * 64)
        client.recv.side_effect = [first, outcome]
        duplicate.recv.return_value = first
        again.recv.return_value = third.recv.return_value = retry
        now = 10

        def revalidation(_):
            nonlocal now
            now += 143.5  # El rechazo del ensayo ocurrió aún dentro de la ventana.
            if expire_on_revalidation:
                now = 10 + ba.ALTA_WINDOW
            if revalidation_error:
                raise revalidation_error

        with (patch.object(ba.socket, "socket", return_value=server),
              patch.object(ba, "uid_of", side_effect=[9000] + [1000] * 8),
              patch.object(ba, "revalidate", side_effect=revalidation) as verify,
              patch.object(ba.time, "monotonic", side_effect=lambda: now),
              patch.object(ba.time, "sleep"), patch("builtins.print")):
            ba.serve_alta("1" * 32, 1000, SELECTION)
        server.bind.assert_called_once_with(ba.mailbox("1" * 32, alta=True))
        status.sendall.assert_called_once_with(b'ALTA')
        for other in (foreign, early, wrong_pin, wrong_sample, duplicate, third):
            other.sendall.assert_not_called()
        grant = b'["fe80::1234", 8770, 190]'
        if outcome == ba.ASK_TIMEOUT:
            self.assertEqual([c.args[0] for c in client.sendall.call_args_list], [grant, b"OK"])
            verify.assert_called_once_with(SELECTION)
            if expire_on_revalidation:
                again.sendall.assert_not_called()
            elif revalidation_error:
                again.sendall.assert_called_once_with(ba.REVALIDATION_FAILED)
            else:
                again.sendall.assert_called_once_with(grant)
        else:
            client.sendall.assert_called_once_with(grant)
            verify.assert_not_called()
            again.sendall.assert_not_called()

    def test_alta_grants_one_explicit_retry_after_authenticated_ask_timeout(self):
        self.exercise_alta(outcome=ba.ASK_TIMEOUT)

    def test_alta_retry_fails_closed_if_revalidation_fails(self):
        for exc in (ValueError("sin MIF"), ConnectionRefusedError(errno.ECONNREFUSED,
                                                                   "Connection refused")):
            with self.subTest(error=exc):
                self.exercise_alta(outcome=ba.ASK_TIMEOUT, revalidation_error=exc)

    def test_alta_retry_not_granted_if_window_expires_during_revalidation(self):
        self.exercise_alta(outcome=ba.ASK_TIMEOUT, expire_on_revalidation=True)

    def test_alta_never_retries_after_disconnect_unknown_result_or_elapsed_window(self):
        for outcome in (b"", b"HTTP_403", b"UPLOAD_AMBIGUOUS", TimeoutError()):
            with self.subTest(outcome=outcome):
                self.exercise_alta(outcome=outcome)

    def test_alta_client_rejects_missing_or_nonroot_socket(self):
        conn = MagicMock()
        conn.__enter__.return_value = conn
        with (patch.object(ba.socket, "socket", return_value=conn),
              patch.object(ba, "current_invocation", return_value="1" * 32),
              patch.object(ba, "uid_of", return_value=1001)):
            conn.connect.side_effect = ConnectionRefusedError
            with self.assertRaisesRegex(ValueError, "no hay ALTA OK"):
                with ba.alta_endpoint(PIN, True):
                    self.fail("permiso inesperado")
            conn.connect.side_effect = None
            with self.assertRaisesRegex(ValueError, "no pertenece a root"):
                with ba.alta_endpoint(PIN, True):
                    self.fail("permiso inesperado")
        conn.sendall.assert_not_called()

    def test_denied_retry_never_calls_sender_and_reports_revalidation(self):
        conn = MagicMock()
        conn.__enter__.return_value = conn
        with (patch.object(ba.socket, "socket", return_value=conn),
              patch.object(ba, "current_invocation", return_value="1" * 32),
              patch.object(ba, "uid_of", return_value=0),
              patch.object(ba, "require_local_user"), patch.object(ba, "sample_bytes"),
              patch.object(ba, "desktop_send") as sender):
            for response, message in ((ba.REVALIDATION_FAILED, "falló la revalidación del par"),
                                      (b"", "envío no autorizado")):
                with self.subTest(response=response):
                    conn.recv.return_value = response
                    with self.assertRaisesRegex(ValueError, message):
                        ba.send_sample(PIN, retry=True)
            sender.assert_not_called()

    def test_sample_send_requires_local_uid_exact_bytes_and_alta(self):
        with TemporaryDirectory() as folder, patch.object(ba, "desktop_send") as desktop:
            sample = Path(folder) / "Hytsidrop-32MB.bin"
            sample.write_bytes(b"xxxx")
            with (patch.object(ba.os, "getuid", return_value=1000),
                  patch.object(ba.os, "geteuid", return_value=0),
                  patch.object(ba, "SAMPLE", sample), patch.object(ba, "SAMPLE_SIZE", 4),
                  patch.object(ba, "SAMPLE_PIN", ba.fingerprint(b"data")),
                  patch.object(ba, "alta_endpoint", side_effect=[ValueError("sin alta"),
                               self.grant()]) as alta):
                with self.assertRaisesRegex(ValueError, "sin sudo"):
                    ba.send_sample(PIN)
                with patch.object(ba.os, "geteuid", return_value=1000):
                    with self.assertRaisesRegex(ValueError, "SHA-256"):
                        ba.send_sample(PIN)
                    alta.assert_not_called()
                    sample.write_bytes(b"data")
                    with self.assertRaisesRegex(ValueError, "sin alta"):
                        ba.send_sample(PIN)
                    desktop.assert_not_called()
                    ba.send_sample(PIN, retry=True)
            args, kwargs = desktop.return_value.send.call_args
            self.assertEqual(args, (((ADDR + "%awdl0", 8770), None, ""), sample, "Hytsidrop"))
            self.assertEqual((kwargs["expected_pin"], kwargs["payload"]), (PIN, b"data"))
            self.assertEqual(alta.call_args.args, (PIN, True))

    @staticmethod
    @contextmanager
    def grant(conn=None):
        yield conn, (ADDR, 8770), "1" * 32, 190

    def test_client_reports_only_first_typed_timeout_and_never_resends(self):
        class AskTimeout(RuntimeError):
            pass

        for retry, exc, ack, now, report, offer in (
            (False, AskTimeout("timeout"), b"OK", 30, True, True),
            (False, AskTimeout("timeout"), b"", 30, True, False),
            (True, AskTimeout("timeout"), b"OK", 30, False, False),
            (False, AskTimeout("timeout"), b"OK", 190, False, False),
            (False, RuntimeError("HTTP 403"), b"OK", 30, False, False),
            (False, TimeoutError("Upload"), b"OK", 30, False, False),
        ):
            with self.subTest(retry=retry, exc=exc, ack=ack, now=now):
                conn = Mock()
                conn.recv.return_value = ack
                sender = SimpleNamespace(AskResponseTimeout=AskTimeout, send=Mock(side_effect=exc))
                with (patch.object(ba, "require_local_user"), patch.object(ba, "sample_bytes"),
                      patch.object(ba, "desktop_send", return_value=sender),
                      patch.object(ba.time, "monotonic", return_value=now),
                      patch.object(ba, "alta_endpoint", return_value=self.grant(conn))):
                    with self.assertRaises((RuntimeError, TimeoutError)) as caught:
                        ba.send_sample(PIN, retry=retry)
                self.assertEqual("Puedes ejecutar reintentar" in str(caught.exception), offer)
                sender.send.assert_called_once()
                if report:
                    conn.sendall.assert_called_once_with(ba.ASK_TIMEOUT)
                else:
                    conn.sendall.assert_not_called()

    def test_client_rechecks_invocation_and_deadline_before_ask(self):
        for invocation, now in (("2" * 32, 30), ("1" * 32, 190)):
            sender = SimpleNamespace(AskResponseTimeout=type("AskTimeout", (RuntimeError,), {}),
                                     send=lambda *a, before_ask, **kw: before_ask())
            with (patch.object(ba, "require_local_user"), patch.object(ba, "sample_bytes"),
                  patch.object(ba, "desktop_send", return_value=sender),
                  patch.object(ba, "alta_endpoint", return_value=self.grant()),
                  patch.object(ba, "current_invocation", return_value=invocation),
                  patch.object(ba.time, "monotonic", return_value=now)):
                with self.assertRaisesRegex(ValueError, "venció o cambió"):
                    ba.send_sample(PIN, retry=True)


if __name__ == "__main__":
    unittest.main()
