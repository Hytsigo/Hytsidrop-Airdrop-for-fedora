//! Passive AWDL receiver measurements. Only aggregate numbers leave the radio loop.
use crate::radiotap::RxRadio;
use serde::{Serialize, Serializer};
use std::collections::{BTreeMap, VecDeque};
use std::sync::{Arc, Mutex};

pub(crate) const WINDOW_US: u64 = 100_000;
pub(crate) const RX_CAPACITY: usize = 16 * 1024;
const HISTORY_CAPACITY: usize = 1200;
const RECEIVER_PORT: [u8; 2] = 8771u16.to_be_bytes();

#[derive(Default, Serialize)]
struct Histogram {
    unknown: u64,
    values: BTreeMap<i16, u64>,
}

impl Histogram {
    fn record<T: Into<i16>>(&mut self, value: Option<T>) {
        match value {
            Some(v) => *self.values.entry(v.into()).or_default() += 1,
            None => self.unknown += 1,
        }
    }
}

#[derive(Default, Serialize)]
struct RadioHistogram {
    frames: u64,
    ht_mcs: Histogram,
    vht_mcs: Histogram,
    width_mhz: Histogram,
    short_gi: Histogram,
    signal_dbm: Histogram,
    ampdu_status_present: u64,
}

impl RadioHistogram {
    fn record(&mut self, radio: RxRadio) {
        self.frames += 1;
        self.ht_mcs.record(radio.ht_mcs);
        self.vht_mcs.record(radio.vht_mcs);
        self.width_mhz.record(radio.width_mhz);
        self.short_gi.record(radio.short_gi.map(u8::from));
        self.signal_dbm.record(radio.signal_dbm);
        self.ampdu_status_present += u64::from(radio.ampdu);
    }
}

// One key per observed combination, not one entry per frame or a dense tensor.
#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
struct RadioKey {
    width_mhz: Option<u8>,
    signal_present: bool,
    ht_mcs: Option<u8>,
    vht_mcs: Option<u8>,
    short_gi: Option<bool>,
    retry: bool,
}

#[derive(Default)]
struct RadioJoint(BTreeMap<RadioKey, u64>);

impl RadioJoint {
    fn record(&mut self, radio: RxRadio, retry: bool) {
        let key = RadioKey {
            width_mhz: radio.width_mhz,
            signal_present: radio.signal_dbm.is_some(),
            ht_mcs: radio.ht_mcs,
            vht_mcs: radio.vht_mcs,
            short_gi: radio.short_gi,
            retry,
        };
        *self.0.entry(key).or_default() += 1;
    }
}

impl Serialize for RadioJoint {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.collect_seq(self.0.iter().map(|(key, &n)| {
            (key.width_mhz, key.signal_present, key.ht_mcs, key.vht_mcs, key.short_gi, key.retry, n)
        }))
    }
}

// Exclusive bins: <=1, <=5, <=20, <=65, <=250, >250 ms.
const DELAY_UPPER_US: [u64; 5] = [1000, 5000, 20_000, 65_000, 250_000];

#[derive(Clone, Default, Serialize)]
pub(crate) struct Delays {
    bins: [u64; 6],
    bin_sum_us: [u64; 6],
    max_us: u64,
    sum_us: u64,
}

impl Delays {
    fn record(&mut self, us: u64) {
        let bin = DELAY_UPPER_US.partition_point(|&limit| us > limit);
        self.bins[bin] += 1;
        self.bin_sum_us[bin] += us;
        self.max_us = self.max_us.max(us);
        self.sum_us += us;
    }
}

#[derive(Default, Serialize)]
pub(crate) struct Monitor {
    frames: u64,
    max_len: usize,
    over_4096: u64,
    truncated: u64,
    read_calls: u64,
    read_frames: u64,
    read_max: usize,
    pub(crate) recv_errors: u64,
    pub(crate) poll_drained: u64,
    pub(crate) parse_or_non_awdl: u64,
    pub(crate) unknown_peer: u64,
    pub(crate) self_echo: u64,
    pub(crate) addba_requests: u64,
    pub(crate) addba_responses: u64,
    pub(crate) addba_send_errors: u64,
    // Linux supplies reset-on-read deltas; null when not sampled/available.
    pub(crate) af_packet_packets: Option<u32>,
    pub(crate) af_packet_drops: Option<u32>,
    pub(crate) af_packet_stats_errors: u64,
}

impl Monitor {
    pub(crate) fn note_read(&mut self, fetched: usize) {
        self.read_calls += u64::from(fetched != 0);
        self.read_frames += fetched as u64;
        self.read_max = self.read_max.max(fetched);
    }

    pub(crate) fn complete_frame<'a>(&mut self, buf: &'a [u8], len: usize) -> Option<&'a [u8]> {
        self.frames += 1;
        self.max_len = self.max_len.max(len);
        self.over_4096 += u64::from(len > 4096);
        let frame = buf.get(..len);
        self.truncated += u64::from(frame.is_none());
        frame
    }
}

#[derive(Clone, Default, Serialize)]
pub(crate) struct SendErrors {
    would_block: u64,
    enobufs: u64,
    enomem: u64,
    interrupted: u64,
    device_unavailable: u64,
    emsgsize: u64,
    short_write: u64,
    other: u64,
}

pub(crate) fn is_would_block(errno: i32) -> bool {
    errno == libc::EAGAIN || errno == libc::EWOULDBLOCK
}

impl SendErrors {
    fn record(&mut self, errno: Option<i32>) {
        let count = match errno {
            None => &mut self.short_write,
            Some(e) if is_would_block(e) => &mut self.would_block,
            Some(libc::ENOBUFS) => &mut self.enobufs,
            Some(libc::ENOMEM) => &mut self.enomem,
            Some(libc::EINTR) => &mut self.interrupted,
            Some(libc::ENETDOWN | libc::ENODEV | libc::ENXIO) => &mut self.device_unavailable,
            Some(libc::EMSGSIZE) => &mut self.emsgsize,
            Some(_) => &mut self.other,
        };
        *count += 1;
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum HoldCause {
    WouldBlock,
    Awdl,
    Other,
}

#[derive(Clone, Default, Serialize)]
pub(crate) struct HoldTimes {
    would_block: Delays,
    awdl: Delays,
    other: Delays,
}

#[derive(Clone, Default, Serialize)]
pub(crate) struct PolloutWakes {
    pub(crate) useful: u64,
    pub(crate) would_block: u64,
    pub(crate) awdl: u64,
    pub(crate) other: u64,
    pub(crate) dropped: u64,
}

#[derive(Clone, Default, Serialize)]
pub(crate) struct RetryHistogram {
    pub(crate) zero: u64,
    pub(crate) one: u64,
    pub(crate) two: u64,
    pub(crate) three: u64,
    pub(crate) four_to_seven: u64,
    pub(crate) eight_to_fifteen: u64,
    pub(crate) sixteen_to_thirty_one: u64,
    pub(crate) thirty_two_or_more: u64,
    pub(crate) max: u64,
}

impl RetryHistogram {
    fn record(&mut self, retries: u64) {
        match retries {
            0 => self.zero += 1,
            1 => self.one += 1,
            2 => self.two += 1,
            3 => self.three += 1,
            4..=7 => self.four_to_seven += 1,
            8..=15 => self.eight_to_fifteen += 1,
            16..=31 => self.sixteen_to_thirty_one += 1,
            _ => self.thirty_two_or_more += 1,
        }
        self.max = self.max.max(retries);
    }
}

/// Cumulative for the radio runtime, even after the oldest windows expire.
#[derive(Clone, Default, Serialize)]
pub(crate) struct BaQosCounters {
    pub(crate) short_payloads: u64,
    pub(crate) batch_calls: u64,
    pub(crate) batch_accepted: [u64; 11],
    pub(crate) prepared: u64,
    pub(crate) prepared_bytes: u64,
    pub(crate) socket_accepted: u64,
    pub(crate) socket_accepted_bytes: u64,
    pub(crate) send_errors: u64,
    pub(crate) dropped: u64,
    pub(crate) unfinished: u64,
    pub(crate) send_error_classes: SendErrors,
    pub(crate) retries_per_frame: RetryHistogram,
    pub(crate) held: u64,
    pub(crate) hold_time: Delays,
    pub(crate) hold_time_by_cause: HoldTimes,
    pub(crate) pollout_wakes: PolloutWakes,
}

impl BaQosCounters {
    pub(crate) fn note_prepared(&mut self, bytes: usize) {
        self.prepared += 1;
        self.prepared_bytes += bytes as u64;
        self.unfinished += 1;
    }

    pub(crate) fn note_send_error(&mut self, errno: Option<i32>) {
        self.send_errors += 1;
        self.send_error_classes.record(errno);
    }

    pub(crate) fn note_accepted(&mut self, bytes: usize, retries: u64) {
        self.socket_accepted += 1;
        self.socket_accepted_bytes += bytes as u64;
        self.unfinished = self.unfinished.saturating_sub(1);
        self.retries_per_frame.record(retries);
    }

    pub(crate) fn note_dropped(&mut self, retries: u64) {
        self.dropped += 1;
        self.unfinished = self.unfinished.saturating_sub(1);
        self.retries_per_frame.record(retries);
    }

    pub(crate) fn note_held(&mut self) {
        self.held += 1;
    }

    pub(crate) fn note_hold_finished(&mut self, us: u64) {
        self.hold_time.record(us);
    }

    pub(crate) fn note_hold_segment(&mut self, cause: HoldCause, us: u64) {
        match cause {
            HoldCause::WouldBlock => &mut self.hold_time_by_cause.would_block,
            HoldCause::Awdl => &mut self.hold_time_by_cause.awdl,
            HoldCause::Other => &mut self.hold_time_by_cause.other,
        }.record(us);
    }
}

#[derive(Default, Serialize)]
pub(crate) struct Window {
    start_ms: u64,
    pub(crate) monitor: Monitor,
    rx_payload_mpdus: u64,
    rx_tcp_payload_bytes: u64,
    rx_gaps: Delays,
    retry_clear: RadioHistogram,
    retry_set: RadioHistogram,
    rx_radio_joint: RadioJoint,
    pub(crate) tap_rx_written: u64,
    pub(crate) tap_rx_full: u64,
    pub(crate) tap_rx_error: u64,
    pub(crate) return_tap_frames: u64,
    pub(crate) return_bare_acks: u64,
    pub(crate) return_injected: u64,
    return_send_errors: u64,
    return_send_error_classes: SendErrors,
    pub(crate) return_dropped: u64,
    pub(crate) return_blind_copies: u64,
    return_blind_errors: u64,
    return_blind_error_classes: SendErrors,
    pub(crate) return_held: u64,
    return_hold_time: Delays,
    return_hold_time_by_cause: HoldTimes,
    pub(crate) return_pollout_wakes: PolloutWakes,
    pub(crate) return_pending: bool,
    pub(crate) ba_qos_total: BaQosCounters,
}

impl Window {
    /// `None` denotes an unexpected non-full datagram, rather than an errno.
    pub(crate) fn note_return_send_error(&mut self, errno: Option<i32>, blind: bool) {
        if blind {
            self.return_blind_errors += 1;
            self.return_blind_error_classes.record(errno);
        } else {
            self.return_send_errors += 1;
            self.return_send_error_classes.record(errno);
        }
    }

    pub(crate) fn note_hold_finished(&mut self, us: u64) {
        self.return_hold_time.record(us);
    }

    pub(crate) fn note_hold_segment(&mut self, cause: HoldCause, us: u64) {
        match cause {
            HoldCause::WouldBlock => &mut self.return_hold_time_by_cause.would_block,
            HoldCause::Awdl => &mut self.return_hold_time_by_cause.awdl,
            HoldCause::Other => &mut self.return_hold_time_by_cause.other,
        }.record(us);
    }
}

#[derive(Default)]
pub(crate) struct History(Mutex<VecDeque<Arc<Window>>>);

impl History {
    pub(crate) fn reset(&self) {
        self.0.lock().unwrap_or_else(|e| e.into_inner()).clear();
    }

    fn push(&self, window: Window) {
        let mut windows = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if windows.len() == HISTORY_CAPACITY {
            windows.pop_front();
        }
        windows.push_back(Arc::new(window));
    }

    pub(crate) fn query(&self, query: &str) -> serde_json::Value {
        let after = param(query, "after_ms");
        let limit = param(query, "n").unwrap_or(100).clamp(1, HISTORY_CAPACITY as u64) as usize;
        let all = self.0.lock().unwrap_or_else(|e| e.into_inner());
        let windows: Vec<_> = match after {
            Some(after) => all.iter().filter(|w| w.start_ms > after).take(limit).cloned().collect(),
            None => all.iter().skip(all.len().saturating_sub(limit)).cloned().collect(),
        };
        let oldest_start_ms = all.front().map(|w| w.start_ms);
        drop(all);

        #[derive(Serialize)]
        struct Response<'a> {
            window_ms: u64,
            delay_bin_upper_us: &'a [u64],
            oldest_start_ms: Option<u64>,
            windows: Vec<&'a Window>,
        }
        // Materialize after releasing the lock; the radio loop never waits for JSON encoding.
        serde_json::to_value(Response {
            window_ms: WINDOW_US / 1000,
            delay_bin_upper_us: &DELAY_UPPER_US,
            oldest_start_ms,
            windows: windows.iter().map(AsRef::as_ref).collect(),
        })
        .expect("aggregate telemetry is serializable")
    }
}

fn param(query: &str, name: &str) -> Option<u64> {
    query.split('&').filter_map(|s| s.split_once('=')).find_map(|(k, v)| {
        (k == name).then(|| v.parse().ok()).flatten()
    })
}

pub(crate) struct Metrics {
    origin_us: u64,
    index: u64,
    previous: Option<(([u8; 6], u16), u64)>,
    pub(crate) window: Window,
}

impl Metrics {
    pub(crate) fn new(origin_us: u64) -> Self {
        Self { origin_us, index: 0, previous: None, window: Window::default() }
    }

    pub(crate) fn advance(
        &mut self, now_us: u64, history: &History, pending: bool,
        read_stats: impl FnOnce() -> Option<(u32, u32)>,
    ) {
        let index = now_us.saturating_sub(self.origin_us) / WINDOW_US;
        if index <= self.index {
            return;
        }
        // PACKET_STATISTICS resets on read. Sample exactly once per closed
        // window, including when a packet batch straddles a boundary.
        let monitor = &mut self.window.monitor;
        if let Some((packets, drops)) = read_stats() {
            monitor.af_packet_packets = Some(packets);
            monitor.af_packet_drops = Some(drops);
        } else {
            monitor.af_packet_stats_errors += 1;
        }
        self.window.return_pending = pending;
        let ba_qos_total = self.window.ba_qos_total.clone();
        history.push(std::mem::replace(&mut self.window, Window {
            start_ms: index * (WINDOW_US / 1000),
            ba_qos_total,
            ..Window::default()
        }));
        // Skipped window indices denote intervals without observations; avoid catch-up work.
        self.index = index;
    }

    pub(crate) fn note_payload_mpdu(
        &mut self, now_us: u64, flow: Option<([u8; 6], u16)>, bytes: usize, radio: RxRadio, retry: bool,
    ) {
        if let (Some(flow), Some((prev_flow, prev_us))) = (flow, self.previous) {
            if prev_flow == flow {
                self.window.rx_gaps.record(now_us.saturating_sub(prev_us));
            }
        }
        self.previous = flow.map(|flow| (flow, now_us));
        self.window.rx_payload_mpdus += 1;
        self.window.rx_tcp_payload_bytes += bytes as u64;
        if retry { &mut self.window.retry_set } else { &mut self.window.retry_clear }.record(radio);
        self.window.rx_radio_joint.record(radio, retry);
    }
}

pub(crate) struct ReceiverTcp {
    pub(crate) remote_port: u16,
    pub(crate) payload_len: usize,
    pub(crate) bare_ack: bool,
}

/// Inspect only the transport header. Match inbound/outbound traffic of the
/// receiver, not mDNS or arbitrary traffic to/from another service.
pub(crate) fn receiver_tcp(eth: &[u8], outgoing: bool) -> Option<ReceiverTcp> {
    let (6, tcp) = crate::discovery::transport(eth)? else { return None };
    let (local, remote) = if outgoing { (0, 2) } else { (2, 0) };
    if tcp[local..local + 2] != RECEIVER_PORT {
        return None;
    }
    let hdr_len = usize::from(tcp[12] >> 4) * 4;
    if !(20..=tcp.len()).contains(&hdr_len) {
        return None;
    }
    let payload_len = tcp.len() - hdr_len;
    Some(ReceiverTcp {
        remote_port: u16::from_be_bytes([tcp[remote], tcp[remote + 1]]),
        payload_len,
        // ACK (possibly ECE/CWR and TCP options), no SYN/FIN/RST/PSH/URG or payload.
        bare_ack: payload_len == 0 && tcp[13] & 0x3f == 0x10,
    })
}

#[cfg(test)]
mod tests {
    #[test]
    fn ba_qos_totals_survive_closed_windows_with_diagnostics() {
        let history = History::default();
        let mut metrics = Metrics::new(0);
        metrics.window.ba_qos_total.note_prepared(1500);
        metrics.window.ba_qos_total.note_send_error(Some(libc::EAGAIN));
        metrics.window.ba_qos_total.note_accepted(1500, 1);
        metrics.advance(WINDOW_US, &history, false, || None);
        metrics.window.ba_qos_total.note_prepared(1500);
        metrics.window.ba_qos_total.note_send_error(Some(libc::ENOBUFS));
        metrics.window.ba_qos_total.note_accepted(1500, 1);
        metrics.advance(2 * WINDOW_US, &history, false, || None);
        let latest = history.query("n=1");
        let totals = &latest["windows"][0]["ba_qos_total"];
        assert_eq!(totals["prepared"], 2);
        assert_eq!(totals["prepared_bytes"], 3000);
        assert_eq!(totals["socket_accepted"], 2);
        assert_eq!(totals["socket_accepted_bytes"], 3000);
        assert_eq!(totals["send_errors"], 2);
        assert_eq!(totals["send_error_classes"]["would_block"], 1);
        assert_eq!(totals["send_error_classes"]["enobufs"], 1);
        assert_eq!(totals["retries_per_frame"]["one"], 2);
        assert_eq!(totals["unfinished"], 0);
    }

    #[test]
    fn ba_qos_diagnostics_partition_errors_retries_and_hold_time() {
        let mut window = Window::default();
        for errno in [
            Some(libc::EAGAIN), Some(libc::EWOULDBLOCK), Some(libc::ENOBUFS),
            Some(libc::ENOMEM), Some(libc::EINTR), Some(libc::ENETDOWN),
            Some(libc::ENODEV), Some(libc::ENXIO), Some(libc::EMSGSIZE),
            None, Some(libc::EINVAL),
        ] {
            window.ba_qos_total.note_send_error(errno);
        }
        for bytes in [1500, 1500, 1500] {
            window.ba_qos_total.note_prepared(bytes);
        }
        assert_eq!(window.ba_qos_total.unfinished, 3);
        window.ba_qos_total.note_accepted(1500, 2);
        window.ba_qos_total.note_accepted(1500, 35);
        window.ba_qos_total.note_dropped(0);
        window.ba_qos_total.note_held();
        window.ba_qos_total.note_hold_finished(1800);
        window.ba_qos_total.note_hold_segment(HoldCause::Awdl, 700);
        window.ba_qos_total.note_hold_segment(HoldCause::WouldBlock, 600);
        window.ba_qos_total.note_hold_segment(HoldCause::Other, 500);

        let value = serde_json::to_value(window.ba_qos_total).unwrap();
        assert_eq!(value["prepared"], 3);
        assert_eq!(value["prepared_bytes"], 4500);
        assert_eq!(value["socket_accepted"], 2);
        assert_eq!(value["socket_accepted_bytes"], 3000);
        assert_eq!(value["send_errors"], 11);
        assert_eq!(value["send_error_classes"], serde_json::json!({
            "would_block": 2, "enobufs": 1, "enomem": 1, "interrupted": 1,
            "device_unavailable": 3, "emsgsize": 1, "short_write": 1, "other": 1
        }));
        assert_eq!(value["dropped"], 1);
        assert_eq!(value["unfinished"], 0);
        assert_eq!(value["retries_per_frame"], serde_json::json!({
            "zero": 1, "one": 0, "two": 1, "three": 0, "four_to_seven": 0,
            "eight_to_fifteen": 0, "sixteen_to_thirty_one": 0,
            "thirty_two_or_more": 1, "max": 35
        }));
        assert_eq!(value["held"], 1);
        assert_eq!(value["hold_time"]["sum_us"], 1800);
        assert_eq!(value["hold_time_by_cause"]["awdl"]["sum_us"], 700);
        assert_eq!(value["hold_time_by_cause"]["would_block"]["sum_us"], 600);
        assert_eq!(value["hold_time_by_cause"]["other"]["sum_us"], 500);
        for legacy in ["prepared", "socket_accepted", "send_errors", "dropped"] {
            assert!(value.get(legacy).is_some(), "missing legacy key {legacy}");
        }
        let serialized = value.to_string();
        assert!(!serialized.contains("EAGAIN"));
        assert!(!serialized.contains("errno"));
    }

    use super::*;

    #[test]
    fn return_send_failures_partition_existing_totals_without_raw_errno() {
        let mut window = Window::default();
        for errno in [
            Some(libc::EAGAIN), Some(libc::EWOULDBLOCK), Some(libc::ENOBUFS),
            Some(libc::ENOMEM), Some(libc::EINTR), Some(libc::ENETDOWN),
            Some(libc::ENODEV), Some(libc::ENXIO), Some(libc::EMSGSIZE),
            None, Some(libc::EINVAL),
        ] {
            window.note_return_send_error(errno, false);
        }
        window.note_return_send_error(Some(libc::ENOBUFS), true);
        window.note_return_send_error(None, true);
        let value = serde_json::to_value(window).unwrap();
        assert_eq!(value["return_send_errors"], 11);
        assert_eq!(value["return_blind_errors"], 2);
        assert_eq!(value["return_send_error_classes"], serde_json::json!({
            "would_block": 2, "enobufs": 1, "enomem": 1, "interrupted": 1,
            "device_unavailable": 3, "emsgsize": 1, "short_write": 1, "other": 1
        }));
        assert_eq!(value["return_blind_error_classes"]["enobufs"], 1);
        assert_eq!(value["return_blind_error_classes"]["short_write"], 1);
        assert_eq!(value["return_blind_error_classes"]["would_block"], 0);
    }

    #[test]
    fn distinguishes_old_limit_full_buffer_and_truncation() {
        let mut monitor = Monitor::default();
        let buf = vec![0; RX_CAPACITY];
        for len in [4096, 4097, RX_CAPACITY] {
            assert_eq!(monitor.complete_frame(&buf, len).unwrap().len(), len);
        }
        assert!(monitor.complete_frame(&buf, RX_CAPACITY + 1).is_none());
        assert_eq!((monitor.frames, monitor.over_4096, monitor.truncated), (4, 3, 1));
        assert_eq!(monitor.max_len, RX_CAPACITY + 1);
    }

    #[test]
    fn reports_windows_retry_cohorts_and_gaps_across_buckets_without_addresses() {
        let history = History::default();
        let mut metrics = Metrics::new(1000);
        let flow = Some(([0xab; 6], 59123));
        let radio = RxRadio { ht_mcs: Some(7), width_mhz: Some(40), ..RxRadio::default() };
        metrics.note_payload_mpdu(90_000, flow, 1200, radio, false);
        metrics.advance(90_000, &history, false, || panic!("premature statistics reset"));
        metrics.advance(112_000, &history, false, || Some((42, 2)));
        metrics.note_payload_mpdu(112_000, flow, 1200, radio, true);
        metrics.note_payload_mpdu(178_000, flow, 1200, radio, false);
        metrics.advance(440_000, &history, true, || None);
        metrics.note_payload_mpdu(440_000, flow, 500, radio, false);
        metrics.note_payload_mpdu(449_000, Some(([0xcd; 6], 59123)), 800, radio, false);
        metrics.advance(501_000, &history, false, || Some((1, 0)));

        let first = &history.query("n=9")["windows"][0];
        assert_eq!(first["start_ms"], 0);
        assert_eq!(first["monitor"]["af_packet_drops"], 2);
        assert_eq!(first["rx_tcp_payload_bytes"], 1200);
        assert_eq!(first["retry_clear"]["width_mhz"]["values"]["40"], 1);
        assert_eq!(first["retry_clear"]["signal_dbm"]["unknown"], 1);
        let later = history.query("after_ms=0&n=2");
        let windows = later["windows"].as_array().unwrap();
        assert_eq!(windows.len(), 2);
        assert!(windows[0]["monitor"]["af_packet_drops"].is_null());
        assert_eq!(windows[0]["monitor"]["af_packet_stats_errors"], 1);
        assert_eq!(windows[1]["monitor"]["af_packet_drops"], 0);
        assert_eq!(windows[0]["rx_gaps"]["bin_sum_us"], serde_json::json!([0, 0, 0, 22000, 66000, 0]));
        assert_eq!(windows[0]["rx_gaps"]["bins"], serde_json::json!([0, 0, 0, 1, 1, 0]));
        assert_eq!(windows[0]["retry_set"]["ht_mcs"]["values"]["7"], 1);
        assert_eq!(windows[1]["start_ms"], 400);
        assert_eq!(windows[1]["rx_gaps"]["bins"], serde_json::json!([0, 0, 0, 0, 0, 1]));
        let serialized = later.to_string();
        assert!(!serialized.contains("59123"));
        assert!(!serialized.contains("171,171"));
    }

    #[test]
    fn delay_buckets_preserve_time_at_boundaries() {
        let mut d = Delays::default();
        for us in [0, 1000, 1001, 5000, 5001, 20000, 65000, 250000, 250001] {
            d.record(us);
        }
        assert_eq!(d.bins, [2, 2, 2, 1, 1, 1]);
        assert_eq!(d.bin_sum_us, [1000, 6001, 25001, 65000, 250000, 250001]);
        assert_eq!(d.sum_us, d.bin_sum_us.iter().sum::<u64>());
    }

    #[test]
    fn radio_joint_keeps_per_mpdu_correlation_and_resets_each_window() {
        let history = History::default();
        let mut metrics = Metrics::new(0);
        let ht = RxRadio { width_mhz: Some(20), ht_mcs: Some(7), ..RxRadio::default() };
        let vht = RxRadio { width_mhz: Some(40), vht_mcs: Some(7), short_gi: Some(true), ..RxRadio::default() };
        for (radio, retry) in [
            (ht, false),
            (RxRadio { signal_dbm: Some(-41), ..ht }, false),
            (RxRadio { signal_dbm: Some(-55), ..ht }, false),
            (RxRadio { signal_dbm: Some(-55), ..ht }, true),
            (RxRadio { short_gi: Some(false), ..ht }, false),
            (vht, true),
            (RxRadio::default(), false),
        ] {
            metrics.note_payload_mpdu(0, None, 1400, radio, retry);
        }
        metrics.advance(WINDOW_US, &history, false, || None);
        metrics.advance(2 * WINDOW_US, &history, false, || None);

        let response = history.query("n=2");
        let window = &response["windows"][0];
        assert_eq!(window["rx_radio_joint"], serde_json::json!([
            [null, false, null, null, null, false, 1],
            [20, false, 7, null, null, false, 1],
            [20, false, 7, null, false, false, 1],
            [20, true, 7, null, null, false, 2],
            [20, true, 7, null, null, true, 1],
            [40, false, null, 7, true, true, 1],
        ]));
        assert_eq!(window["rx_payload_mpdus"], 7);
        assert_eq!(window["retry_clear"]["frames"], 5);
        assert_eq!(window["retry_clear"]["signal_dbm"]["values"]["-41"], 1);
        assert_eq!(window["retry_set"]["frames"], 2);
        assert_eq!(response["windows"][1]["rx_radio_joint"], serde_json::json!([]));
    }

    #[test]
    fn classifies_only_receiver_tcp_and_counts_only_valid_payload() {
        let mut eth = vec![0; 78];
        eth[12..15].copy_from_slice(&[0x86, 0xdd, 0x60]);
        eth[18..20].copy_from_slice(&24u16.to_be_bytes());
        eth[20] = 6;
        eth[54..56].copy_from_slice(&50001u16.to_be_bytes());
        eth[56..58].copy_from_slice(&RECEIVER_PORT);
        eth[66] = 5 << 4;
        eth[67] = 0x10;
        let inbound = receiver_tcp(&eth, false).unwrap();
        assert_eq!((inbound.remote_port, inbound.payload_len, inbound.bare_ack), (50001, 4, false));
        assert!(receiver_tcp(&eth, true).is_none());

        eth[54..56].copy_from_slice(&RECEIVER_PORT);
        eth[56..58].copy_from_slice(&50001u16.to_be_bytes());
        eth[66] = 6 << 4;
        assert!(receiver_tcp(&eth, true).unwrap().bare_ack); // TCP options are not payload.
        assert!(receiver_tcp(&eth[..77], true).is_none());
        eth[66] = 7 << 4;
        assert!(receiver_tcp(&eth, true).is_none());
        eth[66] = 6 << 4;
        eth[67] = 0x11; // FIN + ACK
        assert!(!receiver_tcp(&eth, true).unwrap().bare_ack);
    }
}
