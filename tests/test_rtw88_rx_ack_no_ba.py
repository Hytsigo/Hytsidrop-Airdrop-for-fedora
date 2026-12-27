"""Compile the two real rtw88 BA decisions against a small offline fixture."""
import subprocess
import sys
import tempfile
from pathlib import Path

source = (Path(sys.argv[1]) / "tx.c").read_text()
functions = source[source.index("static bool rtw_txq_check_agg("):
                   source.index("static void rtw_awdl_ba_select_ht40(")]
fixture = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
enum { RTW_TXQ_AMPDU, RTW_TXQ_BLOCK_BA, IEEE80211_AC_VO,
       IEEE80211_TX_CTL_AMPDU, ETH_P_PAE };
struct rtw_sta_info { unsigned tid_ba[1]; };
struct ieee80211_sta { struct rtw_sta_info drv_priv[1]; };
struct ieee80211_txq { unsigned tid; struct ieee80211_sta *sta; };
struct rtw_txq { unsigned flags; struct ieee80211_txq q; };
struct ieee80211_tx_info { unsigned flags; };
struct sk_buff { unsigned ac, protocol; struct ieee80211_tx_info info; };
struct rtw_dev { struct { unsigned ba_candidate, ba_skipped; } awdl_rx_ack; };
static bool awdl_rx_ack_no_ba;
static unsigned queued;
#define rtwtxq_to_txq(t) (&(t)->q)
#define test_bit(n,p) (*(p) & (1U << (n)))
#define set_bit(n,p) (*(p) |= (1U << (n)))
#define IEEE80211_SKB_CB(s) (&(s)->info)
#define skb_get_queue_mapping(s) ((s)->ac)
#define unlikely(x) (x)
#define cpu_to_be16(x) (x)
#define atomic64_inc(p) (++*(p))
#define ieee80211_queue_work(hw,w) (++queued)
"""
checks = r"""
int main(void) {
    for (unsigned i = 0; i < 256; i++) {
        struct rtw_dev dev = {0};
        struct ieee80211_sta sta = {0};
        struct rtw_txq t = {i & 3, {i & 4 ? 3 : 0, i & 8 ? NULL : &sta}};
        struct sk_buff skb = {.ac = i & 16 ? IEEE80211_AC_VO : 0,
                              .protocol = i & 32 ? ETH_P_PAE : 0};
        bool selected = i & 64;
        awdl_rx_ack_no_ba = i & 128;
        queued = 0;
        if (rtw_txq_check_agg(&t, &skb))
            rtw_txq_start_ba(&dev, &t.q, selected);
        bool eligible = !(i & (1 | 2 | 8 | 16 | 32));
        bool candidate = eligible && selected && !(i & 4);
        bool skip = candidate && awdl_rx_ack_no_ba;
        assert(dev.awdl_rx_ack.ba_candidate == candidate);
        assert(dev.awdl_rx_ack.ba_skipped == skip);
        assert(queued == (eligible && !skip));
        assert(sta.drv_priv->tid_ba[0] == (queued << t.q.tid));
        assert(skb.info.flags == (i & 1 ? IEEE80211_TX_CTL_AMPDU : 0));
    }
}
"""
with tempfile.TemporaryDirectory() as tmp:
    binary = Path(tmp) / "check"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
                    "-fsanitize-undefined-trap-on-error", "-x", "c", "-", "-o", binary],
                   input=fixture + functions + checks, text=True, check=True)
    subprocess.run([binary], check=True)
print("OK: 256 combinaciones de selección de BA")
