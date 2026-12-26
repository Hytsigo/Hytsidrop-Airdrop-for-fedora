"""Compile and exercise the patched report hooks with a fake queue and clock.

Usage: python3 -IB tools/test_rtw88_report_diag.py PATH_TO_PATCHED_RTW88
"""

from pathlib import Path
import subprocess
import sys
import tempfile


STUBS = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint64_t u64, atomic64_t;
struct ieee80211_tx_info { struct { void *status_driver_data[2]; } status; };
struct sk_buff { struct ieee80211_tx_info info; struct sk_buff *next; u8 sn, st; };
struct sk_buff_head { struct sk_buff *first; unsigned int len; };
struct timer_list { int unused; };
struct rtw_tx_report { struct sk_buff_head queue; struct timer_list purge_timer; };
struct rtw_dev {
    struct rtw_tx_report tx_report;
    struct { int id; } *chip;
    struct { int type; } hci;
    AWDL_STATE
};
static struct rtw_dev dev;
static u64 clock_ns, jiffies;
static unsigned int acks, failures, rearms;
static struct sk_buff *last;
#define NSEC_PER_MSEC 1000000ULL
#define BUILD_BUG_ON(x) _Static_assert(!(x), #x)
#define IEEE80211_SKB_CB(skb) (&(skb)->info)
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
#define min(a, b) ((a) < (b) ? (a) : (b))
#define min_t(t, a, b) min((t)(a), (t)(b))
#define fls64(n) ((n) ? 64 - __builtin_clzll(n) : 0)
#define div_u64(a, b) ((a) / (b))
#define atomic64_inc(p) (++*(p))
#define ktime_get_ns() clock_ns
#define timer_container_of(p, t, member) (&dev)
#define spin_lock_irqsave(lock, flags) ((flags) = 0)
#define spin_unlock_irqrestore(lock, flags) ((void)(flags))
#define skb_queue_len(q) ((q)->len)
#define skb_queue_empty(q) (!(q)->len)
#define skb_queue_walk(q, skb) for ((skb) = (q)->first; (skb); (skb) = (skb)->next)
#define skb_queue_walk_safe(q, skb, tmp) \
    for ((skb) = (q)->first; (skb) && ((tmp) = (skb)->next, true); (skb) = (tmp))
#define skb_queue_purge(q) (*(q) = (struct sk_buff_head){0})
#define rtw_warn(...) ((void)0)
#define rtw_awdl_ba_match(...) false
#define rtw_awdl_ba_peak(...) ((void)0)
#define RTW_TX_PROBE_TIMEOUT 500
#define RTW_CHIP_TYPE_8723D 2
#define RTW_HCI_TYPE_USB 1
#define msecs_to_jiffies(ms) (ms)
#define mod_timer(timer, when) (assert((when) == jiffies + 500), ++rearms)
#define rtw_c2h_cmd sk_buff
#define get_c2h_from_skb(skb) (skb)
#define C2H_CCX_TX_RPT 0
#define GET_CCX_REPORT_SEQNUM_V0(x) (c2h->sn)
#define GET_CCX_REPORT_STATUS_V0(x) (c2h->st)
#define GET_CCX_REPORT_SEQNUM_V1(x) GET_CCX_REPORT_SEQNUM_V0(x)
#define GET_CCX_REPORT_STATUS_V1(x) GET_CCX_REPORT_STATUS_V0(x)
static void __skb_queue_tail(struct sk_buff_head *q, struct sk_buff *skb)
{
    struct sk_buff **p = &q->first;
    while (*p) p = &(*p)->next;
    skb->next = NULL;
    *p = skb;
    q->len++;
}
static void __skb_unlink(struct sk_buff *skb, struct sk_buff_head *q)
{
    struct sk_buff **p = &q->first;
    while (*p != skb) p = &(*p)->next;
    *p = skb->next;
    q->len--;
}
static void rtw_tx_report_tx_status(struct rtw_dev *rtwdev, struct sk_buff *skb, bool ok)
{
    last = skb;
    if (ok) acks++; else failures++;
}
"""

CASES = r"""
static void enq(struct sk_buff *skb, u8 sn, u64 callback_ns)
{
    if (dev.awdl_ba.report_diag)
        rtw_awdl_ba_report_stamp(skb, callback_ns);
    rtw_tx_report_enqueue(&dev, skb, sn);
}

static void c2h(u8 sn, u8 st, u64 now)
{
    struct sk_buff report = { .sn = sn, .st = st };
    clock_ns = now;
    rtw_tx_report_handle(&dev, &report, C2H_CCX_TX_RPT);
}

int main(void)
{
    struct sk_buff skb[9] = {0};
    typeof(dev.awdl_ba) *p = &dev.awdl_ba;
    const u64 ms = NSEC_PER_MSEC;
    typeof(*dev.chip) chip = { .id = 1 };
    dev.chip = &chip;
    p->enabled = true;
    enq(&skb[0], 0xfc, 0);
    c2h(0xfc, 0, ms);
    assert(last == &skb[0] && acks == 1 && p->enq_mult[0] == 0 && p->c2h_mult[0] == 0);

    p->report_diag = true;
    enq(&skb[0], 0xfc, ms);
    enq(&skb[1], 0xfc, 2 * ms);
    enq(&skb[2], 0x00, 2 * ms);
    c2h(0xfc, 0, 3 * ms);
    assert(last == &skb[0] && p->pending_sn[63] == 1);
    c2h(0xfc, 1, 3 * ms);
    assert(last == &skb[1] && failures == 1 && p->c2h_overlap == 2);
    c2h(0x00, 0, 3 * ms - 1);
    c2h(0x00, 0, 3 * ms);
    assert(last == &skb[2] && p->phy_report_unmatched == 1);
    assert(p->c2h_latency[0] == 1 && p->c2h_latency[1] == 0);
    enq(&skb[0], 0xfc, 3 * ms);
    c2h(0xfc, 1, 4 * ms);
    assert(p->c2h_mult[0] == 3 && p->c2h_mult[1] == 1 && p->c2h_latency[1] == 1);
    assert(p->enq_mult[0] == 3 && p->enq_mult[1] == 1);

    /* Shared timer purge counts every SKB and clears overlap and depth. */
    for (unsigned int i = 0; i < 9; i++)
        enq(&skb[i], 0xfc, (i < 2 ? 0 : 1024) * ms);
    clock_ns = 1024 * ms;
    rtw_tx_report_purge_timer(&dev.tx_report.purge_timer);
    assert(!dev.tx_report.queue.len && !p->pending_sn[63] && !p->overlapped_sn[63]);
    assert(p->enq_mult[7] == 2 && p->purge_age[0] == 7 && p->purge_age[11] == 2);
    assert(p->phy_report_purges == 1 && p->phy_report_collisions == 9);
    enq(&skb[0], 0xfc, 1024 * ms);
    c2h(0xfc, 0, 2048 * ms - 1);
    assert(p->c2h_latency[10] == 1 && p->c2h_overlap == 2 && rearms == 15);
}
"""


def between(source, start, end):
    return source.split(start, 1)[1].split(end, 1)[0]


def main(tree):
    tx = (tree / "tx.c").read_text()
    tx_h = (tree / "tx.h").read_text()
    header = (tree / "main.h").read_text()
    state = between(header, "/* AWDL trial only; changes the offset of bus-private data. */",
                    "} awdl_ba;") + "} awdl_ba;"
    sources = [
        STUBS.replace("AWDL_STATE", state).replace("atomic_t", "int"),
        "static inline void rtw_awdl_ba_report_stamp" + between(
            tx_h, "static inline void rtw_awdl_ba_report_stamp", "void rtw_awdl_ba_init"),
        "static void rtw_awdl_ba_report_enq" + between(
            tx, "static void rtw_awdl_ba_report_enq", "static void rtw_awdl_ba_report_show_times"),
        "void rtw_tx_report_purge_timer" + between(
            tx, "void rtw_tx_report_purge_timer", "EXPORT_SYMBOL(rtw_tx_report_enqueue);"),
        "void rtw_tx_report_handle" + between(
            tx, "void rtw_tx_report_handle", "static u8 rtw_get_mgmt_rate"),
        CASES,
    ]
    with tempfile.TemporaryDirectory() as tmp:
        binary = str(Path(tmp) / "report-diag-test")
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-x", "c", "-", "-o", binary],
                       input="\n".join(sources), text=True, check=True)
        subprocess.run([binary], check=True)
    print("OK: diagnóstico TX, solapamiento persistente, intervalos, C2H huérfano y purga")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
