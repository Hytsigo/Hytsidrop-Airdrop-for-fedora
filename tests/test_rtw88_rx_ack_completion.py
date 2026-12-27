"""Exercise the patched USB callback in userspace with mixed URBs."""

import argparse
import subprocess
import tempfile
from pathlib import Path


HARNESS = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint64_t u64;
#include "awdl_rx_ack.h"

enum {
    IEEE80211_TX_CTL_REQ_TX_STATUS = 1,
    IEEE80211_TX_CTL_NO_ACK = 2,
    IEEE80211_TX_STAT_NOACK_TRANSMITTED = 4,
    IEEE80211_TX_STAT_ACK = 8,
    sock_wfree = 1,
};

struct ieee80211_hw { int unused; };
struct ieee80211_tx_info { unsigned flags; };
struct sk_buff {
    struct ieee80211_tx_info info;
    struct rtw_usb_tx_data data;
    int sk, destructor, truesize, pulled, freed, queued, status;
    bool qos;
    u64 stamped;
    struct sk_buff *next;
};
struct rtw_dev {
    struct ieee80211_hw *hw;
    struct { unsigned tx_pkt_desc_sz; } *chip;
    struct {
        bool report_diag;
        int usb_complete_err, usb_complete_ok, usb_batch[4];
        int usb_sock_owned, usb_sock_truesize, usb_release_err, usb_released;
    } awdl_ba;
    struct { int usb_ok, usb_err, sock_truesize; } awdl_rx_ack;
};
struct rtw_usb_txcb {
    struct rtw_dev *rtwdev;
    struct sk_buff *tx_ack_queue;
    u8 awdl_count, awdl_batch;
    bool freed;
};
struct urb {
    struct rtw_usb_txcb *context;
    int status, actual_length, transfer_buffer_length;
};

#define IEEE80211_SKB_CB(s) (&(s)->info)
#define rtw_usb_get_tx_data(s) (&(s)->data)
#define rtw_awdl_ba_match(d, s, offset) ((s)->qos)
#define atomic64_inc(p) (++*(p))
#define atomic64_add(n, p) (*(p) += (n))
#define ktime_get_ns() 100U
#define skb_pull(s, n) ((s)->pulled += (n))
#define rtw_awdl_ba_report_stamp(s, ns) ((s)->stamped = (ns))
#define ieee80211_free_txskb(hw, s) ((void)(hw), ++(s)->freed)
#define rtw_tx_report_enqueue(d, s, sn) (assert((sn) != 0), ++(s)->queued)
#define ieee80211_tx_info_clear_status(i) \
    ((i)->flags &= ~(IEEE80211_TX_STAT_ACK | IEEE80211_TX_STAT_NOACK_TRANSMITTED))
#define ieee80211_tx_status_irqsafe(hw, s) ((void)(hw), ++(s)->status)
#define kfree(c) ((c)->freed = true)

static struct sk_buff *skb_dequeue(struct sk_buff **queue)
{
    struct sk_buff *skb = *queue;

    if (skb)
        *queue = skb->next;
    return skb;
}
"""

CASES = r"""
static void test_urb(int fault, bool diag)
{
    struct ieee80211_hw hw = {};
    struct rtw_dev dev = { .hw = &hw, .awdl_ba.report_diag = diag };
    typeof(*dev.chip) chip = { .tx_pkt_desc_sz = 40 };
    const unsigned need_status = IEEE80211_TX_CTL_REQ_TX_STATUS;
    const unsigned no_ack = IEEE80211_TX_CTL_NO_ACK;
    struct sk_buff frames[] = {
        { .info.flags = need_status | no_ack, .sk = 1, .destructor = sock_wfree,
          .truesize = 768, .data.awdl_rx_ack = RTW_AWDL_RX_ACK_RELEASE },
        { .info.flags = need_status | no_ack, .sk = 1, .destructor = sock_wfree,
          .truesize = 1024, .data = { .sn = 4, .awdl_rx_ack = RTW_AWDL_RX_ACK_REPORT } },
        { .info.flags = need_status, .sk = 1, .destructor = sock_wfree,
          .truesize = 2048, .qos = true, .data.awdl_usb_release = true },
        { .info.flags = need_status, .data.sn = 8 },
        { .info.flags = no_ack },
        { .info.flags = 0 },
    };
    struct rtw_usb_txcb ctx = {
        .rtwdev = &dev, .tx_ack_queue = frames, .awdl_count = 1, .awdl_batch = 3,
    };
    struct urb urb = {
        .context = &ctx, .status = fault == 1 ? -1 : 0,
        .actual_length = fault == 2 ? 31 : 32, .transfer_buffer_length = 32,
    };
    unsigned i;

    dev.chip = &chip;
    for (i = 0; i + 1 < sizeof(frames) / sizeof(frames[0]); i++)
        frames[i].next = &frames[i + 1];
    rtw_usb_write_port_tx_complete(&urb);
    assert(ctx.freed && !ctx.tx_ack_queue);
    for (i = 0; i < sizeof(frames) / sizeof(frames[0]); i++) {
        assert(frames[i].pulled == 40);
        assert(frames[i].freed + frames[i].queued + frames[i].status == 1);
    }
    assert(frames[0].freed && frames[0].info.flags == (need_status | no_ack));
    assert(frames[1].queued && frames[1].stamped == 100);
    assert(frames[2].freed && !frames[2].stamped);
    assert(frames[3].queued && frames[3].stamped == (diag ? 100 : 0));
    assert(frames[4].status && frames[4].info.flags == (no_ack | IEEE80211_TX_STAT_NOACK_TRANSMITTED));
    assert(frames[5].status && frames[5].info.flags == IEEE80211_TX_STAT_ACK);
    assert(dev.awdl_rx_ack.sock_truesize == 768 + 1024);
    assert(dev.awdl_rx_ack.usb_ok == (fault ? 0 : 2));
    assert(dev.awdl_rx_ack.usb_err == (fault ? 2 : 0));
    assert(dev.awdl_ba.usb_sock_truesize == 2048);
    assert(dev.awdl_ba.usb_released == !fault);
    assert(dev.awdl_ba.usb_release_err == !!fault);
}

int main(void)
{
    int fault;

    for (fault = 0; fault < 3; fault++) {
        test_urb(fault, false);
        test_urb(fault, true);
    }
    puts("rtw88 AWDL TCP ACK: six mixed USB callback cases passed");
    return 0;
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("driver", type=Path, help="patched rtw88 source directory")
    args = parser.parse_args()
    usb = (args.driver / "usb.c").read_text()
    usb_header = (args.driver / "usb.h").read_text()
    data = usb_header[usb_header.index("struct rtw_usb_tx_data {") :]
    data = data[: data.index("};") + 2]
    callback = usb[usb.index("static void rtw_usb_write_port_tx_complete(") :]
    callback = callback[: callback.index("\nstatic int qsel_to_ep(")]
    source = HARNESS.replace("struct sk_buff {", f"{data}\nstruct sk_buff {{", 1)
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "test-completion"
        subprocess.run(
            ["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-I", str(args.driver),
             "-x", "c", "-", "-o", str(exe)],
            input=source + callback + CASES,
            text=True,
            check=True,
        )
        subprocess.run([exe], check=True)


if __name__ == "__main__":
    main()
