"""Compile the USB RX functions from the Linux tree with an in-memory USB bus."""

import argparse
import re
import subprocess
import tempfile
from pathlib import Path


STUBS = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <string.h>

#define GFP_ATOMIC 0
#define GFP_KERNEL 1
typedef int gfp_t;
struct sk_buff { int len; char data[1]; };
struct urb { void *context; int status, actual_length, active, poisoned; };
struct work_struct { int unused; };
struct queue { struct sk_buff *slots[256]; int count; };
struct rx_usb_ctrl_block {
    struct rtw_dev *rtwdev;
    struct urb *rx_urb;
    struct sk_buff *rx_skb;
};
struct rtw_usb {
    struct rtw_dev *rtwdev;
    unsigned rx_count;
    bool rx_measure, rx_stopping;
    unsigned long rx_retry;
    int rx_flight, rx_peak;
    long rx_ok, rx_bytes, rx_empty, rx_errors, rx_submit_errors, rx_retry_count;
    struct rx_usb_ctrl_block rx_cb[RTW_USB_RXCB_MAX];
    struct queue rx_free_queue, rx_queue;
    struct work_struct rx_urb_work, rx_work;
};
struct rtw_dev { struct rtw_usb usb; };
static int alloc_fail, submit_fail, skip_skb, live, submits;
#define rtw_get_usb_priv(dev) (&(dev)->usb)
#define rtw_err(...) ((void)rtwdev)
#define READ_ONCE(v) (v)
#define atomic_inc(x) (++*(x))
#define atomic_dec(x) (--*(x))
#define atomic_dec_and_test(x) (--*(x) == 0)
#define atomic64_inc(x) (++*(x))
#define atomic64_add(n,x) (*(x) += (n))
#define skb_reset_tail_pointer(s) ((void)0)
#define skb_put(s,n) ((s)->len += (n))
#define queue_work(...) ((void)0)
#define container_of(p,t,m) ((t *)((char *)(p) - __builtin_offsetof(t,m)))
#define set_bit(i,p) (*(p) |= 1UL << (i))
#define skb_queue_len_lockless(q) ((q)->count)
#define rtw_awdl_ba_peak(peak,n) do { if (*(peak) < (n)) *(peak) = (n); } while (0)
#define usb_fill_bulk_urb(u,dev,pipe,data,len,cb,ctx) ((u)->context = (ctx))
#define usb_alloc_urb(a,b) fake_alloc()
#define alloc_skb(a,b) (skip_skb ? NULL : calloc(1, sizeof(struct sk_buff)))

static bool test_and_clear_bit(int i, unsigned long *p) {
    bool was = !!(*p & (1UL << i));
    *p &= ~(1UL << i);
    return was;
}
static struct urb *fake_alloc(void) {
    if (alloc_fail == live) return NULL;
    live++;
    return calloc(1, sizeof(struct urb));
}
static int usb_submit_urb(struct urb *u, int gfp) {
    assert(!u->active);
    if (u->poisoned) return -EPERM;
    if (submit_fail) { submit_fail--; return -ENOMEM; }
    submits++;
    u->active = 1;
    return 0;
}
static void skb_queue_tail(struct queue *q, struct sk_buff *s) {
    assert(s && q->count < 256);
    q->slots[q->count++] = s;
}
static struct sk_buff *skb_dequeue(struct queue *q) {
    if (!q->count) return NULL;
    struct sk_buff *s = q->slots[0];
    memmove(q->slots, q->slots+1, --q->count * sizeof(s));
    return s;
}
static void rtw_usb_read_port_complete(struct urb *u);
static void complete(struct urb *u, int status, int size) {
    assert(u->active);
    u->active = 0;
    u->status = status;
    u->actual_length = size;
    rtw_usb_read_port_complete(u);
}
static void usb_kill_urb(struct urb *u) {
    if (u && u->active) complete(u, -ENOENT, 0);
}
static void usb_poison_urb(struct urb *u) {
    assert(u);
    u->poisoned = 1;
    usb_kill_urb(u);
}
static void usb_free_urb(struct urb *u) {
    if (u) { assert(!u->active); live--; free(u); }
}
"""

TEST = r"""
static void run(unsigned count) {
    for (unsigned i = 0; i < count; ++i) {
        struct rtw_usb partial = { .rx_count = count };
        alloc_fail = i;
        assert(rtw_usb_alloc_rx_bufs(&partial) == -ENOMEM);
        assert(!live);
    }
    struct rtw_dev dev = {};
    struct rtw_usb *usb = &dev.usb;
    usb->rtwdev = &dev;
    usb->rx_measure = true;
    usb->rx_count = count;
    alloc_fail = -1;
    submits = 0;
    assert(!rtw_usb_alloc_rx_bufs(usb));
    assert(live == count);
    rtw_usb_setup_rx(&dev);
    assert(usb->rx_flight == count && submits == count);
    for (int i = 0; i < 120; ++i) {
        struct urb *u = usb->rx_cb[i % count].rx_urb;
        complete(u, 0, 100 + i);
        assert(usb->rx_flight == count);
    }
    assert(usb->rx_ok == 120 && usb->rx_bytes == 19140);
    assert(!usb->rx_empty && usb->rx_peak == 120);
    for (int i = 0; i < 120; ++i) {
        struct sk_buff *skb = skb_dequeue(&usb->rx_queue);
        assert(skb && skb->len == 100 + i);
        free(skb);
    }
    complete(usb->rx_cb[0].rx_urb, 0, 23);
    complete(usb->rx_cb[1].rx_urb, 0, RTW_USB_MAX_RECVBUF_SZ);
    assert(usb->rx_errors == 2 && !usb->rx_queue.count);
    submit_fail = 1;
    complete(usb->rx_cb[2].rx_urb, 0, 1200);
    assert(usb->rx_submit_errors == 1 && usb->rx_flight == count - 1);
    rtw_usb_rx_resubmit_work(&usb->rx_urb_work);
    assert(usb->rx_flight == count && !usb->rx_retry);
    skip_skb = 1;
    complete(usb->rx_cb[3].rx_urb, 0, 1300);
    assert(usb->rx_retry_count == 2 && usb->rx_retry == (1UL << 3));
    skip_skb = 0;
    usb->rx_stopping = true;
    rtw_usb_cancel_rx_bufs(usb);
    rtw_usb_rx_resubmit_work(&usb->rx_urb_work);
    assert(usb->rx_flight == 0 && usb->rx_empty == 1);
    for (unsigned i = 0; i < count; ++i) assert(usb->rx_cb[i].rx_urb->poisoned);
    rtw_usb_free_rx_bufs(usb);
    assert(live == 0);
    while (usb->rx_queue.count) free(skb_dequeue(&usb->rx_queue));
    while (usb->rx_free_queue.count) free(skb_dequeue(&usb->rx_free_queue));
}
int main(void) {
    run(4); run(12);
    puts("RX USB 4/12: ordering, partial allocations, resubmit, invalid lengths and teardown OK");
}
"""


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("driver", type=Path)
    root = cli.parse_args().driver
    src = (root / "usb.c").read_text()
    header = (root / "usb.h").read_text()
    constants = re.findall(r"^#define RTW_USB_(?:RXCB_MAX|MAX_RECVBUF_SZ)\s+\d+$", header, re.M)
    start = src.index("static void rtw_usb_read_port_complete(struct urb *urb);")
    functions = src[start:src.index("static int rtw_usb_setup(", start)]
    functions += src[src.index("static void rtw_usb_setup_rx("):src.index("static void rtw_usb_deinit_rx(")]
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "test"
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-fsanitize=undefined",
                        "-fsanitize-undefined-trap-on-error", "-x", "c", "-", "-o", exe],
                       input="\n".join(constants + [STUBS, functions, TEST]), text=True, check=True)
        subprocess.run([exe], check=True)


if __name__ == "__main__":
    main()
