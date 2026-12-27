// Queue tests for isolated network namespaces. No Wi-Fi, files or remote peers.
use super::*;
use std::time::{Duration, Instant};

const COUNT: u32 = 8192;
const PAYLOAD: usize = 1378;
const DST: [u8; 6] = [2, 0, 0, 0, 0, 2];
const SRC: [u8; 6] = [2, 0, 0, 0, 0, 1];

fn segment(index: u32) -> Vec<u8> {
    let mut p = vec![index as u8; 74 + PAYLOAD];
    p[..74].fill(0);
    p[..6].copy_from_slice(&DST);
    p[6..12].copy_from_slice(&SRC);
    p[12..15].copy_from_slice(&[0x86, 0xdd, 0x60]);
    p[18..20].copy_from_slice(&((PAYLOAD + 20) as u16).to_be_bytes());
    p[20] = 6;
    p[54..56].copy_from_slice(&51000u16.to_be_bytes());
    p[56..58].copy_from_slice(&8770u16.to_be_bytes());
    p[58..62].copy_from_slice(&(index * PAYLOAD as u32).to_be_bytes());
    p[66] = 0x50;
    p[67] = 0x10;
    p
}

// The outer Ethernet header exists only on the veth pair. The inner frame
// follows the real filin TID 3 serialization and receive paths.
fn make_frame(index: u32) -> PendingFrame {
    let eth = segment(index);
    let seq = index as u16;
    let body = awdl::encapsulate_ethernet_payload(&eth, seq).unwrap();
    let mut buf = Vec::from(DST);
    buf.extend_from_slice(&SRC);
    buf.extend_from_slice(&[0x88, 0xb5]);
    buf.extend_from_slice(&ba_data(DST, SRC, seq, &body));
    PendingFrame {
        synack: false, receiver_return: false, ba_qos: true, hold: TxHold::default(),
        radiotap_frame: buf, dst: DST, seq, extra_retries: 0, qos_errors: 0,
    }
}

fn wait(fd: i32, events: i16, ms: i32) -> i16 {
    let mut fds = libc::pollfd { fd, events, revents: 0 };
    // SAFETY: fds is a single initialized pollfd, live for the entire call.
    assert!(unsafe { libc::poll(&mut fds, 1, ms) } >= 0);
    assert_eq!(fds.revents & (libc::POLLERR | libc::POLLHUP | libc::POLLNVAL), 0);
    fds.revents
}

#[test]
#[ignore = "requires the isolated veth namespace in tools/bench_filin_queue.sh"]
fn isolated_ba_queue() {
    use crate::os::packet::PacketSocket;
    assert_eq!(std::env::var("HYTSIDROP_VETH_ONLY").as_deref(), Ok("1"));
    let mut names: Vec<_> = std::fs::read_dir("/sys/class/net").unwrap()
        .map(|v| v.unwrap().file_name()).collect();
    names.sort();
    assert_eq!(names, ["hytbench0", "hytbench1", "lo"]);
    let links = Links {
        tap: File::open("/dev/null").unwrap(),
        packet: PacketSocket::open_bound("hytbench0").unwrap(),
        return_tx: None,
        self_addr: SRC, anchor_channel: 149, monitor_iface: "hytbench0".into(),
        host_iface: "hytbench1".into(), pcap: None,
    };
    links.packet.set_send_buffer_bytes(32768).unwrap();
    let rx = PacketSocket::open_bound("hytbench1").unwrap();
    let mut state = crate::state::AwdlState::new(SRC, "local".into(), 149, 0);
    state.enable_fixed_radio();
    let counters = crate::introspect::Counters::new();
    let variants = [(false, false, false), (false, true, false), (false, false, true),
                    (true, false, false), (true, true, false), (true, false, true)];
    for (wide, writable, refill) in variants.into_iter().chain(variants.into_iter().rev()) {
        let mut budget = UploadBudget::default();
        let mut metrics = crate::rx_metrics::Metrics::new(0);
        let start = Instant::now();
        std::thread::scope(|scope| {
            let receiver = scope.spawn(|| {
                let mut buf = [0; 2048];
                for index in 0..COUNT {
                    loop {
                        assert!(start.elapsed() < Duration::from_secs(15), "missing packet {index}");
                        match rx.recv(&mut buf) {
                            Ok(len) if len >= 14 && buf[12..14] == [0x88,0xb5] => {
                                let (_, frames, _, _) = decapsulate_rx_data(&buf[14..len]).unwrap();
                                assert_eq!(frames.len(), 1);
                                assert_eq!(frames[0].bytes, segment(index));
                                break;
                            }
                            Ok(_) => (),
                            Err(e) if e.errno() == libc::EAGAIN => { wait(rx.as_raw_fd(), libc::POLLIN, 100); }
                            Err(e) => panic!("{e:?}"),
                        }
                    }
                }
            });
            for index in 0..COUNT {
                let mut frame = make_frame(index);
                metrics.window.ba_qos_total.note_prepared(frame.radiotap_frame.len());
                loop {
                    assert!(start.elapsed() < Duration::from_secs(15));
                    let now = start.elapsed().as_micros() as u64;
                    // Hold availability constant to isolate local queueing.
                    state.peers.touch(DST, now);
                    if wide { budget.bulk(&links.packet, now); }
                    match try_send_data(&links, &state, now, &mut frame, 0, &counters, &mut metrics.window) {
                        TxOutcome::Sent => break,
                        TxOutcome::Hold(HoldCause::WouldBlock) => {
                            let events = frame.hold.packet_poll_events(writable, now);
                            // A 4 ms maintenance wake represents a quiet monitor.
                            let mut fds = [libc::pollfd { fd: links.packet.as_raw_fd(), events, revents: 0 }];
                            let timer = frame.hold.ba_refill_wait(refill, now);
                            assert!(poll_tx(&mut fds, 4, timer) >= 0);
                            if fds[0].revents & libc::POLLIN != 0 {
                                while links.packet.recv(&mut [0; 2048]).is_ok() {}
                            }
                        }
                        other => panic!("{other:?}"),
                    }
                }
            }
            receiver.join().unwrap();
        });
        let elapsed = start.elapsed().as_secs_f64();
        let qos = &metrics.window.ba_qos_total;
        assert_eq!(qos.socket_accepted, u64::from(COUNT));
        assert_eq!((qos.dropped, qos.unfinished), (0, 0));
        let size = links.packet.send_buffer_bytes().unwrap();
        assert_eq!(size, if wide { UploadBudget::EFFECTIVE } else { 65536 });
        budget.expire(&links.packet, 0, false);
        assert_eq!(links.packet.send_buffer_bytes().unwrap(), 65536);
        println!("veth sndbuf={size} writable={writable} refill={refill} eagain={} MB/s={:.3}",
            qos.send_errors, COUNT as f64 * PAYLOAD as f64 / elapsed / 1e6);
    }
}

// A socket opened inside a network namespace remains there when its thread
// rejoins the other namespace. The Python harness passes both live TAPs.
fn tap_from_env(key: &str) -> File {
    use std::os::fd::FromRawFd;
    let fd = std::env::var(key).unwrap().parse::<i32>().unwrap();
    assert_eq!(std::fs::read_link(format!("/proc/self/fd/{fd}")).unwrap(),
               std::path::PathBuf::from("/dev/net/tun"));
    // SAFETY: duplicate an inherited descriptor before giving it to File.
    let dup = unsafe { libc::fcntl(fd, libc::F_DUPFD_CLOEXEC, 3) };
    assert!(dup >= 0);
    unsafe { File::from_raw_fd(dup) }
}

fn relay(mut links: Links, dst: [u8;6], wide: bool, stop: i32, start: Instant, slots: u8) {
    let mut state = crate::state::AwdlState::new(links.self_addr, "local".into(), 149, 0);
    state.enable_fixed_radio();
    let counters = crate::introspect::Counters::new();
    let mut metrics = crate::rx_metrics::Metrics::new(0);
    let mut budget = UploadBudget::default();
    let mut pending: Option<PendingFrame> = None;
    let mut buf = [0u8; 2048];
    let pollfd = |fd, events| libc::pollfd { fd, events, revents: 0 };
    loop {
        let mut fds = [
            pollfd(links.packet.as_raw_fd(), libc::POLLIN),
            pollfd(links.tap.as_raw_fd(), if pending.is_some() { 0 } else { libc::POLLIN }),
            pollfd(stop, libc::POLLIN),
        ];
        // SAFETY: all three descriptors remain open for the duration of poll.
        let n = unsafe { libc::poll(fds.as_mut_ptr(), 3, 4) };
        assert!(n >= 0);
        if fds[2].revents != 0 { break; }
        assert!(start.elapsed() < Duration::from_secs(240));
        if fds[0].revents & libc::POLLIN != 0 {
            for _ in 0..64 {
                match links.packet.recv(&mut buf) {
                    Ok(n) if n >= 14 && buf[12..14] == [0x88,0xb5] => {
                        let (_, frames, _, _) = decapsulate_rx_data(&buf[14..n]).unwrap();
                        for frame in frames {
                            assert_eq!(links.tap.write(&frame.bytes).unwrap(), frame.bytes.len());
                        }
                    }
                    Ok(_) => (),
                    Err(e) if e.errno() == libc::EAGAIN => break,
                    Err(e) => panic!("{e:?}"),
                }
            }
        }
        let now = start.elapsed().as_micros() as u64;
        // Model the candidate EAW sequences, not RF losses. Let the real
        // fixed-channel gate see stale evidence throughout each absence.
        let slot = (now / 65_536) % 16;
        let away = match slots {
            16 => false,
            15 => slot == 8,
            11 => matches!(slot, 6..=8 | 14..=15),
            _ => unreachable!(),
        };
        let heard = if away { now - crate::schedule::FIXED_HEARD_WINDOW_US - 1 } else { now };
        state.peers.touch(dst, heard);
        budget.expire(&links.packet, now, true);
        for _ in 0..32 {
            let mut frame = if let Some(old) = pending.take() { old } else {
                let n = match links.tap.read(&mut buf) {
                    Ok(n) => n,
                    Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => break,
                    Err(e) => panic!("{e:?}"),
                };
                let eth = &buf[..n];
                if !eth.starts_with(&dst) { continue; }
                let seq = state.next_data_seq();
                let body = awdl::encapsulate_ethernet_payload(eth, seq).unwrap();
                let qos = links.self_addr == SRC && bulk_segment(eth).is_some();
                let mut wire = Vec::from(dst);
                wire.extend_from_slice(&links.self_addr);
                wire.extend_from_slice(&[0x88, 0xb5]);
                if qos {
                    if wide { budget.bulk(&links.packet, now); }
                    wire.extend(ba_data(dst, links.self_addr, seq, &body));
                    metrics.window.ba_qos_total.note_prepared(wire.len());
                } else {
                    let mac = ieee80211::build_data_frame(dst, links.self_addr, AWDL_BSSID, seq << 4, &body);
                    wire.extend(prefixed_tx_rate(mac, false, 149, 0, UploadRate::Default));
                }
                PendingFrame {
                    synack: false, receiver_return: false, ba_qos: qos, hold: TxHold::default(),
                    radiotap_frame: wire, dst, seq, extra_retries: 0, qos_errors: 0,
                }
            };
            match try_send_data(&links, &state, now, &mut frame, 0, &counters, &mut metrics.window) {
                TxOutcome::Sent => (),
                TxOutcome::Hold(HoldCause::WouldBlock | HoldCause::Awdl) => { pending = Some(frame); break; }
                other => panic!("{other:?}"),
            }
        }
    }
    if links.self_addr == SRC {
        let q = &metrics.window.ba_qos_total;
        assert!(q.socket_accepted > 0);
        println!("stack qos={} eagain={} dropped={}", q.socket_accepted, q.send_errors, q.dropped);
    }
}

#[test]
#[ignore = "requires the private TAPs in tools/bench_filin_queue.sh --stack"]
fn isolated_tls_stack() {
    assert_eq!(std::env::var("HYTSIDROP_VETH_ONLY").as_deref(), Ok("1"));
    let mut names: Vec<_> = std::fs::read_dir("/sys/class/net").unwrap()
        .map(|v| v.unwrap().file_name()).collect();
    names.sort();
    assert_eq!(names, ["hytbench0", "hytbench1", "hyttap0", "lo"]);
    let links = |iface: &str, addr, env| Links {
        tap: tap_from_env(env),
        packet: open_monitor_packet(iface, Some("short")).unwrap(),
        return_tx: None,
        self_addr: addr, anchor_channel: 149, monitor_iface: iface.into(),
        host_iface: "local".into(), pcap: None,
    };
    let a = links("hytbench0", SRC, "HYT_TAP_A");
    let b = links("hytbench1", DST, "HYT_TAP_B");
    let wide = std::env::var("HYT_WIDE").unwrap() == "1";
    let stop = std::env::var("HYT_STOP").unwrap().parse::<i32>().unwrap();
    let slots = std::env::var("HYT_SLOTS").unwrap().parse::<u8>().unwrap();
    let start = Instant::now();
    println!("READY");
    std::io::stdout().flush().unwrap();
    std::thread::scope(|s| {
        s.spawn(move || relay(a, DST, wide, stop, start, slots));
        relay(b, SRC, false, stop, start, slots);
    });
}

#[test]
#[ignore = "requires the isolated veth namespace in tools/bench_filin_queue.sh --pairs"]
fn isolated_pairs() {
    use crate::os::packet::PacketSocket;
    assert_eq!(std::env::var("HYTSIDROP_VETH_ONLY").as_deref(), Ok("1"));
    let mut names: Vec<_> = std::fs::read_dir("/sys/class/net").unwrap()
        .map(|v| v.unwrap().file_name()).collect();
    names.sort();
    assert_eq!(names, ["hytbench0", "hytbench1", "lo"]);
    let index = os::netdev::ifindex("hytbench0") as i32;
    let rx = PacketSocket::open_bound("hytbench1").unwrap();
    let links = Links {
        tap: File::open("/dev/null").unwrap(),
        packet: PacketSocket::open_bound("hytbench0").unwrap(),
        return_tx: None,
        self_addr: SRC, anchor_channel: 149, monitor_iface: "hytbench0".into(),
        host_iface: "hytbench1".into(), pcap: None,
    };
    links.packet.set_send_buffer_bytes(32768).unwrap();
    let mut state = crate::state::AwdlState::new(SRC, "local".into(), 149, 0);
    state.enable_fixed_radio();
    state.tx_seq = u16::MAX;
    let counters = crate::introspect::Counters::new();
    let mut metrics = crate::rx_metrics::Metrics::new(0);
    if std::env::var_os("HYT_PAIR_WINDOW").is_some() {
        for window in [false, true, true, false] {
            isolated_retry(&links, &rx, &mut state, &counters, window);
        }
        return;
    }
    for mode in ["base", "burst", "split", "split", "burst", "base"] {
        let mut budget = UploadBudget::default();
        let mut usb = UsbTx { ifindex: index, ..Default::default() };
        usb.select(mode == "split", UploadRate::Adaptive(51000));
        let start = Instant::now();
        let mut held = 0;
        std::thread::scope(|scope| {
            let receiver = scope.spawn(|| {
                let mut buf = [0; 4096];
                for pair in 0..COUNT / 2 {
                    loop {
                        assert!(start.elapsed() < Duration::from_secs(10), "missing pair {pair}");
                        match rx.recv(&mut buf) {
                            Ok(len) if len >= 14 && buf[12..14] == [0x88,0xb5] => {
                                let (_, frames, _, _) = decapsulate_rx_data(&buf[14..len]).unwrap();
                                assert_eq!(frames.len(), 2);
                                assert_eq!(frames[0].bytes, segment(pair * 2));
                                assert_eq!(frames[1].bytes, segment(pair * 2 + 1));
                                break;
                            }
                            Ok(_) => (),
                            Err(e) if e.errno() == libc::EAGAIN => { wait(rx.as_raw_fd(), libc::POLLIN, 100); }
                            Err(e) => panic!("{e:?}"),
                        }
                    }
                }
            });
            for i in (0..COUNT).step_by(2) {
                let seq = state.next_data_seq();
                let mut bytes = Vec::from(DST);
                bytes.extend_from_slice(&SRC);
                bytes.extend_from_slice(&[0x88,0xb5]);
                bytes.extend_from_slice(&amsdu(&[&segment(i), &segment(i+1)], seq).unwrap());
                let mut frame = PendingFrame {
                    synack: false, receiver_return: false, ba_qos: false,
                    hold: TxHold { usb_port: 51000, usb_pair: true, ..Default::default() },
                    radiotap_frame: bytes, dst: DST, seq, extra_retries: 0, qos_errors: 0,
                };
                loop {
                    assert!(start.elapsed() < Duration::from_secs(10));
                    let now = start.elapsed().as_micros() as u64;
                    state.peers.touch(DST, now);
                    if mode == "burst" { budget.bulk(&links.packet, now); }
                    match routed_data(&mut usb, &links, &state, now, &mut frame, 0, &counters, &mut metrics.window) {
                        TxOutcome::Sent => break,
                        TxOutcome::Hold(HoldCause::WouldBlock) => {
                            held += 1;
                            let pfd = usb.pollfd(now);
                            if pfd.fd >= 0 {
                                if wait(pfd.fd, pfd.events, 4) & libc::POLLOUT != 0 { usb.wake(now); }
                            } else {
                                std::thread::sleep(Duration::from_millis(4));
                            }
                        }
                        other => panic!("{other:?}"),
                    }
                }
                assert_eq!(state.next_data_seq(), seq.wrapping_add(1));
            }
            receiver.join().unwrap();
        });
        let elapsed = start.elapsed().as_secs_f64();
        if mode == "split" {
            assert!(!usb.failed);
            assert_eq!(usb.accepted, u64::from(COUNT / 2));
            let tx = usb.socket.as_ref().unwrap();
            assert_eq!(tx.statistics().unwrap(), (0, 0));
            assert_eq!(tx.recv(&mut [0; 128]).unwrap_err().errno(), libc::EAGAIN);
            usb.select(false, UploadRate::Adaptive(0));
            while links.packet.recv(&mut [0; 4096]).is_ok() {}
        }
        assert_eq!(links.packet.send_buffer_bytes().unwrap(),
            if mode == "burst" { UploadBudget::EFFECTIVE } else { 65536 });
        budget.expire(&links.packet, 0, false);
        assert_eq!(links.packet.send_buffer_bytes().unwrap(), 65536);
        println!("pairs mode={mode} eagain={held} MB/s={:.3}", (COUNT as usize * PAYLOAD) as f64 / elapsed / 1e6);
    }
}

// Real AF_PACKET pressure. Feed the same logical segments to both policies,
// including singleton fallback. Validate the full decoded stream on the peer.
fn isolated_retry(
    links: &Links, rx: &os::packet::PacketSocket, state: &mut crate::state::AwdlState,
    counters: &crate::introspect::Counters, window: bool,
) {
    let mut metrics = crate::rx_metrics::Metrics::new(0);
    let mut guard = PairGuard { selective: true, track_pairs: true, ..Default::default() };
    let mut usb = UsbTx::default();
    let mut paired = 0;
    let start = Instant::now();
    let mut rx_wakes = 0;
    let inject_rx = std::env::var_os("HYT_PAIR_RX").is_some();
    std::thread::scope(|scope| {
        // Simulate unrelated monitor activity at the transmitting socket.
        // The separate thread and private veth never touch the radio.
        let (stop, done) = std::sync::mpsc::channel::<()>();
        if inject_rx {
            scope.spawn(move || {
                let tx = os::packet::PacketSocket::open_bound("hytbench1").unwrap();
                let mut reverse = [0u8; 64];
                reverse[..6].copy_from_slice(&SRC);
                reverse[6..12].copy_from_slice(&DST);
                reverse[12..14].copy_from_slice(&[0x88, 0xb6]);
                while matches!(done.recv_timeout(Duration::from_micros(200)),
                    Err(std::sync::mpsc::RecvTimeoutError::Timeout))
                {
                    assert_eq!(tx.send(&reverse).unwrap(), reverse.len());
                }
            });
        }
        let receiver = scope.spawn(|| {
            let mut buf = [0; 4096];
            let mut index = 0;
            while index < COUNT {
                assert!(start.elapsed() < Duration::from_secs(15), "missing {index}");
                match rx.recv(&mut buf) {
                    Ok(n) if n >= 14 && buf[12..14] == [0x88, 0xb5] => {
                        let (_, frames, _, _) = decapsulate_rx_data(&buf[14..n]).unwrap();
                        for f in frames {
                            assert_eq!(f.bytes, segment(index));
                            index += 1;
                        }
                    }
                    Ok(_) => (),
                    Err(e) if e.errno() == libc::EAGAIN => { wait(rx.as_raw_fd(), libc::POLLIN, 100); }
                    Err(e) => panic!("{e:?}"),
                }
            }
            assert_eq!(index, COUNT);
        });
        let mut stream: std::collections::VecDeque<_> = (0..COUNT).map(segment).collect();
        while let Some(first) = stream.pop_front() {
            let seq = state.next_data_seq();
            let body = awdl::encapsulate_ethernet_payload(&first, seq).unwrap();
            let mac = ieee80211::build_data_frame(DST, SRC, AWDL_BSSID, seq << 4, &body);
            let wrap = |inner: Vec<u8>| [&DST[..], &SRC, &[0x88, 0xb5], &inner].concat();
            let mut frame = PendingFrame {
                synack: false, receiver_return: false, ba_qos: false, hold: TxHold::default(),
                radiotap_frame: wrap(prefixed_tx_rate(mac, true, 149, 0, UploadRate::Amsdu)),
                dst: DST, seq, extra_retries: 0, qos_errors: 0,
            };
            let mut send = |p: &mut PendingFrame, st: &crate::state::AwdlState| {
                routed_data(&mut usb, links, st, host_time_us(), p, 0, counters, &mut metrics.window)
            };
            state.peers.touch(DST, host_time_us());
            assert!(guard.fresh(&first));
            if let Some((bytes, 2)) = aggregate_prefix(&first, &stream, 1, seq) {
                let original = std::mem::replace(&mut frame.radiotap_frame, wrap(bytes));
                frame.hold.usb_pair = true;
                let result = send(&mut frame, state);
                guard.note_pair_attempt(result);
                if result == TxOutcome::Sent {
                    guard.finish_pair(&stream.pop_front().unwrap());
                    state.next_data_seq();
                    paired += 1;
                    continue;
                }
                frame.hold.usb_pair = false;
                let bytes = std::mem::replace(&mut frame.radiotap_frame, original);
                assert!(guard.retain(bytes, result, false, window.then(host_time_us)));
            }
            loop {
                assert!(start.elapsed() < Duration::from_secs(15));
                let now = host_time_us();
                state.peers.touch(DST, now);
                match guard.retry_pending(&mut frame, state, &mut stream, &mut paired, now, &mut send) {
                    TxOutcome::Sent => break,
                    TxOutcome::Hold(HoldCause::WouldBlock) => {
                        let mut fds = [libc::pollfd { fd: links.packet.as_raw_fd(), events: libc::POLLIN, revents: 0 }];
                        let delay = guard.poll_wait(host_time_us());
                        assert!(poll_tx(&mut fds, 4, delay) >= 0);
                        if fds[0].revents & libc::POLLOUT != 0 { guard.writable(); }
                        if fds[0].revents & libc::POLLIN != 0 {
                            rx_wakes += 1;
                            while links.packet.recv(&mut [0; 4096]).is_ok() {}
                        }
                    }
                    other => panic!("{other:?}"),
                }
            }
        }
        receiver.join().unwrap();
        drop(stop);
    });
    assert_eq!(paired, guard.pair_sent + guard.recovered);
    if inject_rx { assert!(rx_wakes > 0); }
    assert!(guard.retained > 0);
    assert_eq!(rx.statistics().unwrap().1, 0);
    println!("window={window} rx={rx_wakes} pairs={paired} held={} recovered={} late={} exhausted={} wakes={} MB/s={:.3}",
        guard.retained, guard.recovered, guard.late_recovered, guard.exhausted, guard.writable_wakes,
        (COUNT as usize * PAYLOAD) as f64 / start.elapsed().as_secs_f64() / 1e6);
}

// No sockets or privileges. Replay a continuously backlogged TAP against a
// finite TX queue with variable completion times and stale AWDL evidence.
// The queue/times are a model; aggregation, retry, sequencing and decoding
// use the production functions. Compare goodput only within a model row.
#[test]
fn modeled_pair_retention() {
    use crate::schedule::{fixed_send_decision, DataSendDecision};
    use std::collections::VecDeque;

    fn run(retain: bool, window: bool, away_slots: u64, pair_us: u64, single_us: u64, offer_us: u64) -> (u64, PairGuard) {
        const CAPACITY: usize = 65536;
        let mut state = crate::state::AwdlState::new(SRC, "local".into(), 149, 0);
        state.tx_seq = u16::MAX - 300;
        let mut guard = PairGuard { selective: true, ..Default::default() };
        let mut pending = None;
        let mut buffered = VecDeque::new();
        let mut queue: VecDeque<(u64, usize, usize)> = VecDeque::new();
        let (mut next, mut decoded, mut delivered, mut paired, mut used) = (0, 0, 0, 0, 0);
        let mut heard = 0;
        let mut next_announce = 102_400;
        let mut busy = 0;
        let mut now = 0;
        loop {
            assert!(now <= 30_000_000, "model failed to drain");
            while queue.front().is_some_and(|item| item.0 <= now) {
                let (_, charge, count) = queue.pop_front().unwrap();
                used -= charge;
                delivered += count as u32;
            }
            if delivered == COUNT { break; }
            let slot = (now / 65_536) % 16;
            if slot < 16 - away_slots { heard = now; }
            state.peers.touch(DST, heard);
            if now >= next_announce {
                state.next_data_seq();
                next_announce += 102_400;
            }
            let mut send = |frame: &mut PendingFrame, state: &crate::state::AwdlState| {
                match fixed_send_decision(&DST, &state.peers, now) {
                    DataSendDecision::Send => (),
                    DataSendDecision::Hold => return TxOutcome::Hold(HoldCause::Awdl),
                    DataSendDecision::Drop => panic!("modeled peer disappeared"),
                }
                let (charge, service, expected) = if frame.hold.usb_pair {
                    (4096, pair_us, 2)
                } else {
                    (2304, single_us, 1)
                };
                if used + charge > CAPACITY { return TxOutcome::Hold(HoldCause::WouldBlock); }
                let (_, frames, _, _) = decapsulate_rx_data(&frame.radiotap_frame).unwrap();
                assert_eq!(frames.len(), expected);
                for decoded_frame in frames {
                    assert_eq!(decoded_frame.bytes, segment(decoded));
                    decoded += 1;
                }
                used += charge;
                // Occasional multi-ms completions, as in the physical USB
                // runs. The observed frequency is not a model calibration.
                let extra = if decoded % 113 < expected as u32 { 3_000 } else { 0 };
                busy = busy.max(now) + service + extra;
                queue.push_back((busy, charge, expected));
                TxOutcome::Sent
            };
            let outcome = if let Some(mut frame) = pending.take() {
                let result = guard.retry_pending(&mut frame, &mut state, &mut buffered, &mut paired, now, &mut send);
                if matches!(result, TxOutcome::Hold(_)) { pending = Some(frame); }
                result
            } else if next < COUNT || !buffered.is_empty() {
                let eth = buffered.pop_front().unwrap_or_else(|| { let p = segment(next); next += 1; p });
                if next < COUNT {
                    buffered.push_back(segment(next));
                    next += 1;
                }
                let seq = state.next_data_seq();
                let body = awdl::encapsulate_ethernet_payload(&eth, seq).unwrap();
                let mac = ieee80211::build_data_frame(DST, SRC, AWDL_BSSID, seq << 4, &body);
                let mut frame = PendingFrame {
                    synack: false, receiver_return: false, ba_qos: false, hold: TxHold::default(),
                    radiotap_frame: prefixed_tx_rate(mac, true, 149, 0, UploadRate::Amsdu),
                    dst: DST, seq, extra_retries: 0, qos_errors: 0,
                };
                if guard.fresh(&eth) {
                    if let Some((aggregate, count)) = aggregate_prefix(&eth, &buffered, 1, seq) {
                        assert_eq!(count, 2);
                        let original = std::mem::replace(&mut frame.radiotap_frame, aggregate);
                        frame.hold.usb_pair = true;
                        let result = send(&mut frame, &state);
                        frame.hold.usb_pair = false;
                        guard.note_pair_attempt(result);
                        if result == TxOutcome::Sent {
                            assert!(guard.fresh(&buffered.pop_front().unwrap()));
                            state.next_data_seq();
                            paired += 1;
                            now += offer_us;
                            continue;
                        }
                        let aggregate = std::mem::replace(&mut frame.radiotap_frame, original);
                        if retain && guard.retain(aggregate, result, false, window.then_some(now)) {
                            pending = Some(frame);
                            now += 250;
                            continue;
                        }
                    }
                }
                let result = send(&mut frame, &state);
                if matches!(result, TxOutcome::Hold(_)) { pending = Some(frame); }
                result
            } else {
                now = queue.front().unwrap().0;
                continue;
            };
            if matches!(outcome, TxOutcome::Hold(_)) { now += 250; }
            else { assert_eq!(outcome, TxOutcome::Sent); now += offer_us; }
        }
        assert_eq!((decoded, delivered, used), (COUNT, COUNT, 0));
        assert_eq!(paired, guard.pair_sent + guard.recovered);
        assert_eq!(guard.retained, guard.recovered + guard.seq_changed + guard.exhausted);
        if offer_us == 0 { assert!(guard.pair_would_block > 0); }
        if offer_us > pair_us { assert!(guard.pair_awdl > 0); }
        if retain { assert!(guard.recovered > 0); }
        (now, guard)
    }

    for (away, pair, single, offer) in [
        (0, 680, 640, 0), (1, 680, 640, 0), (5, 680, 640, 0),
        (1, 680, 640, 500), (1, 680, 640, 750), (1, 250, 220, 0),
    ] {
        let mut control = None;
        for (retain, window) in [(false, false), (true, false), (true, true)] {
            let (elapsed_us, g) = run(retain, window, away, pair, single, offer);
            if retain && !window { control = Some((elapsed_us, g.exhausted)); }
            if window && offer == 0 && pair == 680 {
                let (old_us, old_exhausted) = control.unwrap();
                assert!(g.late_recovered > 0 && g.exhausted < old_exhausted);
                assert!(elapsed_us < old_us);
            }
            println!("retain={retain} window={window} away={away}/16 pair_us={pair} single_us={single} offer_us={offer} \
                model_MB/s={:.3} paired={}/{} initial_hold_awdl={} initial_would_block={} \
                recovered={} seq_changed={} exhausted={}",
                f64::from(COUNT) * PAYLOAD as f64 / elapsed_us as f64,
                g.pair_sent + g.recovered, COUNT / 2, g.pair_awdl, g.pair_would_block,
                g.recovered, g.seq_changed, g.exhausted);
        }
    }
}

#[test]
#[ignore = "requires the isolated veth namespace in tools/bench_filin_queue.sh --rx"]
fn isolated_rx_bursts() {
    use crate::os::packet::{PacketSocket, RxQueue};
    assert_eq!(std::env::var("HYTSIDROP_VETH_ONLY").as_deref(), Ok("1"));
    let mut names: Vec<_> = std::fs::read_dir("/sys/class/net").unwrap()
        .map(|v| v.unwrap().file_name()).collect();
    names.sort();
    assert_eq!(names, ["hytbench0", "hytbench1", "lo"]);
    let tx = PacketSocket::open_bound("hytbench0").unwrap();
    let rx = PacketSocket::open_bound("hytbench1").unwrap();
    // Send bursts before reading to isolate the cost of draining queued packets.
    // Time only the read loop and verify every sequence separately.
    for batch in [false, true, true, false, false, true] {
        let mut queue = RxQueue::new(batch);
        let mut calls = 0;
        let mut elapsed = Duration::ZERO;
        let mut decoded = Duration::ZERO;
        for base in (0..COUNT).step_by(32) {
            for index in base..base + 32 {
                let frame = make_frame(index).radiotap_frame;
                assert_eq!(tx.send(&frame).unwrap(), frame.len());
            }
            let mut received = 0;
            while received < 32 {
                let begin = Instant::now();
                let (buf, len, fetched) = match queue.next(&rx, 32 - received) {
                    Ok(msg) => msg,
                    Err(e) if e.errno() == libc::EAGAIN => {
                        assert_ne!(wait(rx.as_raw_fd(), libc::POLLIN, 500), 0);
                        continue;
                    }
                    Err(e) => panic!("{e:?}"),
                };
                elapsed += begin.elapsed();
                calls += usize::from(fetched > 0);
                let start = Instant::now();
                assert_eq!(&buf[12..14], &[0x88, 0xb5]);
                let (_, frames, _, _) = decapsulate_rx_data(&buf[14..len]).unwrap();
                decoded += start.elapsed();
                assert_eq!(frames.len(), 1);
                assert_eq!(frames[0].bytes, segment(base + received as u32));
                received += 1;
            }
        }
        let (_, drops) = rx.statistics().unwrap();
        assert_eq!(drops, 0);
        eprintln!("batch={batch} frames={COUNT} reads={calls} read_us={} decode_us={} drops={drops}",
                  elapsed.as_micros(), decoded.as_micros());
    }
}
#[test]
#[ignore = "requires an isolated network namespace with only lo, brought up"]
fn isolated_rx_return_packet_socket() {
    assert_eq!(std::env::var("HYTSIDROP_RETURN_NETNS").as_deref(), Ok("1"));
    // An unprivileged network namespace can still see the host's sysfs mount.
    let devices = std::fs::read_to_string("/proc/net/dev").unwrap();
    let names: Vec<_> = devices.lines().skip(2)
        .filter_map(|line| line.split_once(':').map(|(name, _)| name.trim()))
        .collect();
    assert_eq!(names, ["lo"]);

    let monitor = open_monitor_packet("lo", Some("1")).unwrap();
    let bytes = monitor.send_buffer_bytes().unwrap();
    let tx = ReturnTx::open(os::netdev::ifindex("lo") as i32, bytes).unwrap();
    assert_eq!(tx.packet.send_buffer_bytes(), Ok(bytes));

    let mut frame = [0x42; 60];
    frame[..14].copy_from_slice(&[2, 0, 0, 0, 0, 2, 2, 0, 0, 0, 0, 1, 0x88, 0xb5]);
    assert_eq!(tx.packet.send_tx(tx.ifindex, &frame), Ok(frame.len()));
    let mut fds = [libc::pollfd { fd: monitor.as_raw_fd(), events: libc::POLLIN, revents: 0 }];
    assert_eq!(poll_tx(&mut fds, 1000, None), 1);
    assert_eq!(fds[0].revents, libc::POLLIN);
    let mut received = [0; 60];
    assert_eq!(monitor.recv(&mut received), Ok(frame.len()));
    assert_eq!(received, frame);
    assert!(crate::rx_metrics::is_would_block(tx.packet.recv(&mut received).unwrap_err().errno()));
}
