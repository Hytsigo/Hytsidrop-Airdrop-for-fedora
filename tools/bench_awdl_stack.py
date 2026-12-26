"""Private IPv6/TLS endpoints for bench_filin_queue.sh --stack. No RF traffic."""
import fcntl
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_upload_queue import run, tls_contexts


def tap(index, delay):
    iface = f'hyttap{index}'
    fd = os.open('/dev/net/tun', os.O_RDWR | os.O_NONBLOCK)
    # Linux TUNSETIFF, IFF_TAP | IFF_NO_PI. Closing the fd removes the device.
    fcntl.ioctl(fd, 0x400454ca, struct.pack('16sH22x', iface.encode(), 0x1002))
    peer = 1 - index
    for command in (
        f'ip link set {iface} address 02:00:00:00:00:0{index+1} addrgenmode none mtu 1450 up',
        f'ip -6 addr add fd00:1::{index+1}/64 dev {iface} nodad',
        f'ip -6 neigh replace fd00:1::{peer+1} lladdr 02:00:00:00:00:0{peer+1} nud permanent dev {iface}',
        f'tc qdisc replace dev {iface} root netem limit 2048 delay {delay}ms',
    ):
        subprocess.run(command.split(), check=True)
    return fd


def main(binary):
    if (os.environ.get('HYTSIDROP_VETH_ONLY') != '1' or
            sorted(n for _, n in socket.if_nameindex()) != ['hytbench0', 'hytbench1', 'lo']):
        raise SystemExit('requires tools/bench_filin_queue.sh --stack')
    slots = int(os.environ.get('HYT_SLOTS', '16'))
    if slots not in (11, 15, 16):
        raise SystemExit('HYT_SLOTS must be 11, 15 or 16')
    orig = os.open('/proc/self/ns/net', os.O_RDONLY)
    slow = os.environ.get('HYT_SLOW') == '1'
    delay = 100 if slow else 12
    first = tap(0, delay)
    os.unshare(os.CLONE_NEWNET)
    second = tap(1, delay)
    with socket.socket(socket.AF_INET6) as listener, tempfile.TemporaryDirectory() as temp:
        listener.bind(('fd00:1::2', 8770))
        long_run = os.environ.get('HYT_LONG') == '1'
        if slow or long_run:
            listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_WINDOW_CLAMP, 420480)
        listener.listen()
        listener.settimeout(15)
        os.setns(orig, os.CLONE_NEWNET)
        server, client = tls_contexts(temp)
        pairs = [('fixed', 0), ('lowat', 0), ('lowat', 1)]
        size_mib = 128 if long_run else 32
        if slow:
            size_mib = 2
            pairs = pairs[:2]
        for mode, wide in ([('lowat', 0)] if long_run else pairs + pairs[::-1]):
            stop, signal = os.pipe()
            env = dict(os.environ, HYT_TAP_A=str(first), HYT_TAP_B=str(second),
                       HYT_SLOTS=str(slots), HYT_STOP=str(stop), HYT_WIDE=str(wide))
            cmd = [binary, '--ignored', '--exact', 'runtime::queue_bench::isolated_tls_stack', '--nocapture']
            with subprocess.Popen(cmd, pass_fds=(first, second, stop), stdout=subprocess.PIPE,
                                  env=env, text=True) as relay:
                os.close(stop)
                try:
                    for line in relay.stdout:
                        if line.strip() == 'READY':
                            break
                    else:
                        raise RuntimeError('relay not ready')
                    row = run(listener, server, client, mode, size_mib << 20)
                finally:
                    os.close(signal)
                output = relay.stdout.read()
                if relay.wait() != 0:
                    raise RuntimeError(output)
                stats = next(s for s in output.splitlines() if s.startswith('stack qos='))
                print(json.dumps(dict(row, slots=slots, wide=wide, delay_ms=delay, stats=stats)), flush=True)
    for fd in (first, second, orig):
        os.close(fd)


if __name__ == '__main__':
    main(sys.argv[1])
