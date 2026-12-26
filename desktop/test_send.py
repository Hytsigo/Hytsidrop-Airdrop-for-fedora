import hashlib
import io
import os
from pathlib import Path
import plistlib
import socket
import tempfile
import threading
import time
import unittest
import zlib
from unittest.mock import Mock, patch

import send


class UploadTest(unittest.TestCase):
    def test_only_silence_waiting_for_ask_status_qualifies(self):
        class Wire(io.RawIOBase):
            def __init__(self, prefix):
                self.prefix = prefix

            def readable(self):
                return True

            def readinto(self, buf):
                if not self.prefix:
                    raise TimeoutError()
                n = min(len(buf), len(self.prefix))
                buf[:n], self.prefix = self.prefix[:n], self.prefix[n:]
                return n

        cases = ((b'', send.AskResponseTimeout),
                 (b'HTTP/1.1 403', RuntimeError),
                 (b'HTTP/1.1 403 Forbidden\r\n', RuntimeError),
                 (b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n', RuntimeError),
                 (b'HTTP/1.1 200 OK\r\n', RuntimeError),
                 (b'HTTP/1.1 200 OK\r\nContent-Length: 1\r\n\r\n', RuntimeError))
        for prefix, expected in cases:
            with (self.subTest(prefix=prefix), patch.object(send, 'advertising'),
                  patch.object(send, 'connection') as connection,
                  io.BufferedReader(Wire(prefix)) as stream):
                conn = connection.return_value
                conn.sock.getpeercert.return_value = b'peer'

                def getresponse():
                    response = conn.response_class(Mock(makefile=Mock(return_value=stream)))
                    conn.close.side_effect = response.close
                    response.begin()
                    return response

                conn.getresponse.side_effect = getresponse
                with self.assertRaises(expected) as caught:
                    send.send(('local', b'peer', None), Path('sample.bin'), 'test', payload=b'test')
                self.assertIs(type(caught.exception), expected)
                self.assertEqual([c.args[1] for c in conn.request.call_args_list], ['/Ask'])

    def test_timeout_writing_ask_or_starting_upload_does_not_qualify(self):
        for phases in (['/Ask'], ['/Ask', '/Upload']):
            with (self.subTest(phases=phases), patch.object(send, 'advertising'),
                  patch.object(send, 'connection') as connection,
                  patch.object(send, 'tcp_sample', side_effect=OSError)):
                conn = connection.return_value
                conn.sock.getpeercert.return_value = b'peer'
                conn.getresponse.return_value = Mock(status=200)
                conn.request.side_effect = [None] * (len(phases) - 1) + [TimeoutError()]
                with self.assertRaises(RuntimeError) as caught:
                    send.send(('local', b'peer', None), Path('sample.bin'), 'test', payload=b'test')
                self.assertIs(type(caught.exception), RuntimeError)
                self.assertEqual([c.args[1] for c in conn.request.call_args_list], phases)

    def test_pinned_payload_rejects_der_change_before_any_http(self):
        with (patch.object(send, 'advertising'), patch.object(send, 'connection') as connect):
            conn = connect.return_value
            conn.sock.getpeercert.return_value = b'changed'
            with self.assertRaisesRegex(RuntimeError, 'pin del ensayo'):
                send.send(('local', None, None), Path('unused.bin'), 'test',
                          expected_pin=hashlib.sha256(b'original').hexdigest(), payload=b'test')
            conn.request.assert_not_called()
            conn.close.assert_called_once()

    def test_pinned_payload_uses_verified_in_memory_bytes_and_disallows_reconnect(self):
        data = b'snapshot'
        with (patch.object(send, 'RATE_FILE', Path('/nonexistent-hytsidrop-test-selector')),
              patch.object(send, 'advertising'), patch.object(send, 'tcp_sample', side_effect=OSError),
              patch.object(send, 'connection') as connect, patch.object(send, 'archive') as archive):
            conn = connect.return_value
            conn.sock.getpeercert.return_value = b'peer'
            conn.getresponse.side_effect = [Mock(status=200), Mock(status=200)]

            def inspect_archive(file, name, size):
                self.assertEqual((file.read(), name, size), (data, 'unused.bin', len(data)))
                return len(data), [data]

            archive.side_effect = inspect_archive
            send.send(('local', None, None), Path('unused.bin'), 'test',
                      expected_pin=hashlib.sha256(b'peer').hexdigest(), payload=data)
            self.assertEqual(conn.auto_open, 0)
            conn.connect.assert_called_once()
            conn.send.assert_called_once_with(data)

    def exercise_upload(self, failure=None):
        # Sparse input, bounded memory. Exercise the real sender without BLE or Wi-Fi.
        size = 1_083_300_000
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(send, 'RATE_FILE', Path(folder) / 'selector'), \
                patch.object(send, 'advertising'), \
                patch.object(send, 'connection') as connect, \
                patch.object(send, 'tcp_sample', side_effect=OSError):
            path = Path(folder) / 'prueba.mov'
            with path.open('wb') as f:
                f.truncate(size)
            conn = connect.return_value
            conn.sock.getpeercert.return_value = b'peer'
            conn.getresponse.side_effect = [Mock(status=200), Mock(status=200)]
            written = 0

            def consume(frame):
                nonlocal written
                if failure == 'reset' and written >= 391_470_139:
                    raise ConnectionResetError()
                written += len(frame)

            # Mock.call_args_list would retain every frame of the large file.
            conn.send = consume
            if failure == 'final':
                conn.getresponse.side_effect = [Mock(status=200), TimeoutError()]
            try:
                send.send(('local', b'peer', None), path, 'test')
            finally:
                conn.close.assert_called_once()
                ask, upload = conn.request.call_args_list
                self.assertEqual(ask.args[:2], ('POST', '/Ask'))
                self.assertEqual(upload.args, ('POST', '/Upload'))
                info = plistlib.loads(ask.args[2])['Files'][0]
                self.assertEqual(info['FileSize'], size)
                headers = upload.kwargs['headers']
                self.assertEqual(headers['TotalBytes'], str(size))
                if failure != 'reset':
                    self.assertEqual(int(headers['Content-Length']), written)

    def test_large_upload(self):
        self.exercise_upload()

    def test_reset_mid_upload(self):
        with self.assertRaisesRegex(RuntimeError, 'reinició.*36%'):
            self.exercise_upload('reset')

    def test_no_success_without_final_confirmation(self):
        with self.assertRaisesRegex(RuntimeError, 'confirmación final'):
            self.exercise_upload('final')

    @patch("time.time", return_value=1700000000)
    def test_wire_size_and_contents(self, _):
        name = "vídeo.mov"
        root = send.entry(1, ".", 0o40755, 0)
        end = send.entry(0, "TRAILER!!!", 0, 0)
        header = len(root) + len(send.entry(2, "./" + name, 0o100644, 0))
        for size in [0, 1, 300000, 1048576] + [
            send.BLOCK * i - header - offset
            for i in (1, 2) for offset in (-1, 0, 1, len(end), len(end)-1)
        ]:
            with self.subTest(size=size):
                raw = os.urandom(size)
                length, frames = send.archive(io.BytesIO(raw), name, size)
                wire = b"".join(frames)
                self.assertEqual(len(wire), length)
                decoded = bytearray()
                while wire:
                    n = int.from_bytes(wire[:4], "big")
                    stop = 4 + (n & 0x7fffffff)
                    self.assertLessEqual(stop, len(wire))
                    data, wire = wire[4:stop], wire[stop:]
                    if not n & 0x80000000:
                        data = zlib.decompress(data)
                    self.assertTrue(0 < len(data) <= 65536)
                    if wire:
                        self.assertEqual(len(data), 65536)
                    decoded.extend(data)
                self.assertEqual(decoded, root + send.entry(
                    2, "./" + name, 0o100644, size) + raw + end)

    def test_truncated(self):
        with self.assertRaises(OSError):
            _, frames = send.archive(io.BytesIO(bytes(70000)), "x", 100000)
            list(frames)

    def test_triple_socket_limits_ipv6_mss(self):
        import socket
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as listener:
            listener.bind(("::1", 0))
            listener.listen()
            with send.triple_socket(listener.getsockname()[:2], 2) as client:
                with listener.accept()[0] as peer:
                    self.assertLessEqual(client.getsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG), 1180)
                    client.sendall(b"ok")
                    self.assertEqual(peer.recv(2), b"ok")

class UploadQueueTest(unittest.TestCase):
    def test_queue_progress_counts_pending_and_waits_for_http(self):
        with patch.object(send.fcntl, "ioctl") as ioctl:
            def status(pending):
                ioctl.return_value = send.struct.pack("=I", pending)
                return send.upload_progress(7, 1_000_000, 1_000_000, 1_000_000, 1)
            self.assertIn("50.0% · 0.50 MB/s", status(500_000))
            self.assertIn("0.0% · 0.00 MB/s", status(1_001_000))
            self.assertIn("99.9%", status(0))
            ioctl.side_effect = OSError()
            self.assertIn("procesados en el PC", status(0))

    def test_linux_queue_progress_empty(self):
        with socket.socket() as sock:
            self.assertIn("99.9%", send.upload_progress(sock, 80, 80, 50, 1))

    @unittest.skipUnless(hasattr(socket, 'TCP_NOTSENT_LOWAT'), 'Linux TCP_NOTSENT_LOWAT')
    def test_preserves_autotuning_and_does_not_affect_other_sockets(self):
        with socket.socket() as target, socket.socket() as other:
            original = target.getsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF)
            other_lowat = other.getsockopt(socket.IPPROTO_TCP, socket.TCP_NOTSENT_LOWAT)
            send.configure_upload_queue(target)
            self.assertEqual(target.getsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF), original)
            self.assertEqual(target.getsockopt(socket.IPPROTO_TCP, socket.TCP_NOTSENT_LOWAT), 131072)
            self.assertEqual(other.getsockopt(socket.IPPROTO_TCP, socket.TCP_NOTSENT_LOWAT), other_lowat)

    def test_unsupported_kernel_keeps_previous_policy(self):
        sock = Mock()
        with patch.object(socket, 'TCP_NOTSENT_LOWAT', 25, create=True):
            sock.setsockopt.side_effect = [OSError(), None]
            send.configure_upload_queue(sock)
            self.assertEqual(sock.setsockopt.call_args.args, (socket.SOL_SOCKET, socket.SO_SNDBUF, 131072))
        with patch.object(socket, 'TCP_NOTSENT_LOWAT', None, create=True):
            sock.reset_mock(side_effect=True)
            send.configure_upload_queue(sock)
            sock.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_SNDBUF, 131072)


class AdaptiveTest(unittest.TestCase):
    def test_ack_progress_and_bounded_recovery(self):
        policy = send.RatePolicy(100)
        self.assertTrue(policy.fast)
        # Idle and a closed receive window aren't evidence against the rate.
        for t, pending, window in [(0, False, 1), (2, True, 0), (4, True, 1),
                                   (4.5, True, 1)]:
            self.assertIsNone(policy.update(t, 100, pending, window))
        self.assertIs(policy.update(4.75, 100, True, 1), False)
        self.assertIsNone(policy.update(5, 100, True, 1))
        for i in (1, 2):
            self.assertIsNone(policy.update(5 + i, 100 + i * 100000, True, 1))
        self.assertIs(policy.update(8, 300100, True, 1), True)
        self.assertIsNone(policy.update(9, 300100, True, 1))
        self.assertIs(policy.update(10, 300100, True, 1), False)
        for i in (1, 2, 3):
            self.assertIsNone(policy.update(10 + i, 300100 + i * 100000, True, 1))

    def test_startup_ack_progress_disarms_short_timeout(self):
        policy = send.RatePolicy(100)
        self.assertIsNone(policy.update(0, 100, True, 1))
        self.assertIsNone(policy.update(.5, 300100, True, 1))
        self.assertIsNone(policy.update(1.5, 300100, True, 1))
        self.assertIs(policy.update(2.5, 300100, True, 1), False)

    def test_short_tcp_info(self):
        from unittest.mock import Mock
        sock = Mock()
        sock.getsockopt.return_value = bytes(231)
        with self.assertRaises(OSError):
            send.tcp_sample(sock)

    def test_observer_restores_after_exception(self):
        with tempfile.TemporaryDirectory() as d, socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            selector = Path(d) / "rate"
            selector.write_bytes(b"auto:00000\n")
            with patch.object(send, "RATE_FILE", selector), patch.object(
                    send, "tcp_sample", return_value=send.TcpSample(0, True, 1, 0, 1, 0, 0, 0, 0)):
                with self.assertRaisesRegex(RuntimeError, "cancel"):
                    with send.adaptive_upload(sock, time.monotonic(), 0):
                        self.assertEqual(selector.read_text(), f"auto:{sock.getsockname()[1]:05d}\n")
                        raise RuntimeError("cancel")
                self.assertEqual(selector.read_bytes(), b"auto:00000\n")

    def test_selects_only_after_accepted_ask_and_restores_during_blocked_write(self):
        with (tempfile.TemporaryDirectory() as d, socket.socket() as sock,
              patch.object(send, 'advertising'), patch.object(send, 'connection') as connect,
              patch.object(send, 'tcp_sample', return_value=send.TcpSample(500, True, 65536, 0, 1, 0, 0, 0, 0))):
            sock.bind(('127.0.0.1', 0))
            selector = Path(d) / 'rate'
            idle = b'auto:00000\n'
            active = f'auto:{sock.getsockname()[1]:05d}\n'.encode()
            selector.write_bytes(idle)
            conn = connect.return_value
            conn.sock = Mock(wraps=sock, family=sock.family)
            conn.sock.getpeercert = Mock(return_value=b'peer')

            def drain(*_):
                self.assertEqual(selector.read_bytes(), idle)
                return b''

            drained = Mock(side_effect=drain)
            conn.getresponse.side_effect = [Mock(status=200, read=drained), Mock(status=200)]

            def request(_, path, *args, **kwargs):
                self.assertEqual(selector.read_bytes(), idle if path == '/Ask' else active)

            def stalled_send(_):
                started = time.monotonic()
                self.assertEqual(selector.read_bytes(), active)
                while time.monotonic() - started < 1.5 and selector.read_bytes() == active:
                    time.sleep(.01)
                self.assertEqual(selector.read_bytes(), idle)
                self.assertGreaterEqual(time.monotonic() - started, .65)

            conn.request.side_effect = request
            conn.send.side_effect = stalled_send
            with patch.object(send, 'RATE_FILE', selector):
                send.send(('local', b'peer', None), Path('test.bin'), 'test', payload=b'abc')
            drained.assert_called_once()
            conn.connect.assert_called_once()

    def test_does_not_overwrite_manual_stock_or_another_port(self):
        with tempfile.TemporaryDirectory() as d, socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            selector = Path(d) / 'rate'
            for token in (b'24\n', b'amsdu3\n', b'default\n', b'auto:01234\n', b'auto:bad!!\n'):
                with (self.subTest(token=token), patch.object(send, 'RATE_FILE', selector),
                      patch.object(send.os, 'pwrite') as write):
                    selector.write_bytes(token)
                    with send.adaptive_upload(sock, time.monotonic(), 0):
                        self.assertEqual(selector.read_bytes(), token)
                    write.assert_not_called()

    def test_does_not_claim_locked_idle_selector(self):
        with tempfile.TemporaryDirectory() as d, socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            selector = Path(d) / 'rate'
            selector.write_bytes(b'auto:00000\n')
            with (selector.open('rb') as owner, patch.object(send, 'RATE_FILE', selector),
                  patch.object(send.os, 'pwrite') as write):
                send.fcntl.flock(owner, send.fcntl.LOCK_EX | send.fcntl.LOCK_NB)
                with send.adaptive_upload(sock, time.monotonic(), 0):
                    self.assertEqual(selector.read_bytes(), b'auto:00000\n')
                write.assert_not_called()

    def test_observer_measures_tcp_ack_at_startup_and_during_steady_upload(self):
        with (tempfile.TemporaryDirectory() as d, socket.socket() as listener,
              socket.socket() as sock, patch.object(send, 'sys', stderr=io.StringIO()) as log):
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            sock.connect(listener.getsockname())
            with listener.accept()[0] as peer, patch.object(send, 'RATE_FILE', Path(d) / 'missing'):
                sock.settimeout(1)
                peer.settimeout(1)
                started, baseline = time.monotonic(), send.tcp_sample(sock)[0]
                with send.adaptive_upload(sock, started, baseline):
                    sock.sendall(b'x' * 4096)
                    self.assertEqual(len(peer.recv(4096, socket.MSG_WAITALL)), 4096)
                    threading.Event().wait(5.2)
                    sock.sendall(b'y' * 2048)
                    self.assertEqual(peer.recv(2048, socket.MSG_WAITALL), b'y' * 2048)
                    threading.Event().wait(1.05)
            samples = [dict(field.split('=') for field in line.split('startup: ')[1].split())
                       for line in log.stderr.getvalue().splitlines() if 'startup:' in line]
            self.assertEqual([float(s['target'][:-1]) for s in samples], [.5, 1, 2, 5])
            self.assertEqual([int(s['delta_acked']) for s in samples], [4096, 0, 0, 0])
            self.assertAlmostEqual(sum(float(s['interval'][:-1]) for s in samples),
                                   float(samples[-1]['elapsed'][:-1]), places=2)
            for sample in samples:
                self.assertEqual(int(sample['tcp_acked']), 4096)
                self.assertLess(abs(float(sample['elapsed'][:-1]) - float(sample['target'][:-1])), .2)
            steady = [dict(field.split('=') for field in line.split('steady: ')[1].split())
                      for line in log.stderr.getvalue().splitlines() if 'steady:' in line]
            self.assertEqual(len(steady), 1)
            sample = steady[0]
            self.assertEqual((sample['target'], int(sample['delta_acked']), int(sample['tcp_acked'])),
                             ('6s', 2048, 6144))
            self.assertEqual((sample['notsent'], sample['unacked_segs'], sample['delta_retrans_bytes']),
                             ('0', '0', '0'))
            self.assertLess(abs(float(sample['interval'][:-1]) - 1), .2)
