"""Compile the private driver's pre-flow filter against synthetic frames."""
from pathlib import Path
import subprocess
import sys
import tempfile

source = (Path(sys.argv[1]) / "tx.c").read_text()
matcher = source[source.index("static bool rtw_awdl_nonqos("):
                 source.index("static bool rtw_txq_check_agg(")]
fixture = r"""
#include <assert.h>
#include <stdbool.h>
#include <string.h>
typedef unsigned char u8;
enum { ETH_ALEN=6, NL80211_IFTYPE_ADHOC=1, NL80211_BAND_5GHZ=2,
       IEEE80211_TX_CTL_INJECTED=1, IEEE80211_TX_CTL_TX_OFFCHAN=2,
       IEEE80211_TX_CTL_HW_80211_ENCAP=4, IEEE80211_TX_CTL_AMPDU=8 };
struct ieee80211_vif { int type; struct { bool ibss_joined; } cfg; u8 addr[6]; };
struct ieee80211_txq {
    struct ieee80211_vif *vif; int tid; struct sta { u8 addr[6]; } *sta;
};
struct ieee80211_tx_info { struct { void *vif; } control; int band, flags; };
struct sk_buff { u8 data[40]; unsigned len; struct ieee80211_tx_info info; };
struct rtw_dev { struct { bool enabled; } awdl_ba; };
static bool awdl_nonqos_no_ba;
#define IEEE80211_SKB_CB(s) (&(s)->info)
#define READ_ONCE(x) (x)
#define skb_headlen(s) ((s)->len)
"""
checks = r"""
int main(void) {
    struct rtw_dev d = {{true}};
    struct ieee80211_vif v = {1,{true},{2,1}};
    struct sta s = {{2,2}};
    struct ieee80211_txq q = {&v,0,&s};
    struct sk_buff b = {{8,0,0,0,2,2,0,0,0,0,2,1,0,0,0,0,
        0,0x25,0,0xff,0x94,0x73,0,0,0xaa,0xaa,3,0,0x17,0xf2,
        8,0,3,4,0,0,0,0,0x86,0xdd},40,{{&v},2,1}};
#define match() rtw_awdl_nonqos(&d,&q,&b)
    assert(!match());
    awdl_nonqos_no_ba = true;
    assert(match());
    for (int i=0;i<40;i++) {
        b.len=i;
        assert(!match());
    }
    b.len=40;
    for (int i=0;i<40;i++) {
        b.data[i]^=1;
        assert(match()==(i==2 || i==3 || i==23 || i==34 || i==35));
        b.data[i]^=1;
    }
    b.data[0]=0x88;
    assert(!match());
    b.data[0]=8;
    q.tid=3;
    assert(!match());
    q.tid=0;
    for (int f=0;f<16;f++) {
        b.info.flags=f;
        assert(match()==(f==1));
    }
    b.info.flags=1;
    d.awdl_ba.enabled=false;
    assert(!match());
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "check"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-x", "c", "-", "-o", exe],
                   input=fixture + matcher + checks, text=True, check=True)
    subprocess.run([exe], check=True)
