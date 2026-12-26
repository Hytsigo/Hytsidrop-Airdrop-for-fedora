"""Exercise the USB patch's actual policy with synthetic metadata. No radio."""
from pathlib import Path
import subprocess
import tempfile
import sys

root = Path(__file__).resolve().parents[1]
driver = Path(sys.argv[1]).resolve().parent
src = (driver / 'usb.c').read_text()
policy = src[src.index('static bool rtw_usb_awdl_rate('):src.index('static int rtw_usb_tx_write(')]
wide = 'static bool awdl_vht80;' in src
subprocess.run(['git', 'apply', '--check', '-R', '--directory=' + str(driver.parents[4].relative_to(root)),
                'patches/rtw88-usb-awdl-vht80.patch' if wide else 'patches/rtw88-usb-awdl-rates.patch'], cwd=root, check=True)
program = r"""
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
typedef uint8_t u8;
typedef uint64_t u64;
enum {RTW_CHIP_TYPE_8821C=1, IEEE80211_TX_CTL_INJECTED=2,
      IEEE80211_TX_CTRL_RATE_INJECT=4, NL80211_BAND_5GHZ=1, NL80211_IFTYPE_ADHOC=1,
      RTW_CHANNEL_WIDTH_40=1, RTW_CHANNEL_WIDTH_20=0, DESC_RATE6M=4, DESC_RATE24M=8,
      DESC_RATE54M=11, DESC_RATEMCS7=19, RTW_RATEID_GN_N1SS=5,
      IEEE80211_TX_RC_MCS=1, IEEE80211_TX_RC_40_MHZ_WIDTH=2,
      IEEE80211_TX_CTL_REQ_TX_STATUS=8, IEEE80211_TX_CTL_NO_ACK=16, SKBTX_ANY_TSTAMP=7,
      IEEE80211_TX_RC_VHT_MCS=4, IEEE80211_TX_RC_80_MHZ_WIDTH=16,
      RTW_CHANNEL_WIDTH_80=2, DESC_RATEVHT1SS_MCS7=51, RTW_RATEID_ARFR1_AC_1SS=10,
      ETH_ALEN=6};
struct ieee80211_hdr {int frame_control; u8 addr1[6],addr2[6],addr3[6];};
struct ieee80211_vif {int type; u8 addr[6];};
struct ieee80211_tx_rate {int idx, flags;};
struct ieee80211_tx_info {
    int flags,band,status_data_idr,status_data;
    struct {struct ieee80211_tx_rate rates[1]; struct ieee80211_vif *vif; int flags;} control;
};
struct sk_buff {struct ieee80211_hdr *data; struct ieee80211_tx_info info; int len,tx_flags,sk;};
struct ieee80211_supported_band {int n_bitrates; struct {int bitrate;} bitrates[3];};
struct rtw_dev {
    struct chip {int id;} *chip;
    struct {int primary_channel,current_channel,current_band_width;} hal;
    struct hw {struct phy {struct ieee80211_supported_band *bands[2];} *wiphy;} *hw;
};
struct rtw_tx_pkt_info {
    int rate_id,bw,rate,sn;
    bool report,use_rate,dis_rate_fallback,ampdu_en,short_gi;
};
static int selected,oversize,early,awdl_release,station,awdl_vht80;
#define __aligned(x)
#define READ_ONCE(x) (x)
#define IEEE80211_SKB_CB(s) (&(s)->info)
#define skb_headlen(s) ((s)->len)
#define skb_shinfo(s) (s)
#define ieee80211_is_data_present(f) ((f)&8)
#define ieee80211_has_tods(f) ((f)&256)
#define ieee80211_has_fromds(f) ((f)&512)
#define is_multicast_ether_addr(a) ((a)[0]&1)
#define ether_addr_equal(a,b) (!memcmp(a,b,6))
#define rcu_read_lock()
#define rcu_read_unlock()
#define ieee80211_find_sta(v,a) (station)
#define sk_requests_wifi_status(s) (s)
#define ktime_get_ns() 123
#define atomic64_inc(a) (++*(a))
""" + policy + r"""
int main(void) {
    int cases=0;
    for (int mode=0;mode<MODES;mode++)
    for (int enable=0;enable<2;enable++)
    for (int test=0;test<=(mode==3?38:34);test++) {
        struct ieee80211_supported_band band={3,{{240},{540},{60}}};
        struct phy phy={{NULL,&band}};
        struct hw hw={&phy};
        struct chip chip={1};
        struct rtw_dev dev={&chip,{149,151,1},&hw};
        struct ieee80211_vif vif={1,{2}};
        struct ieee80211_hdr h={8,{4},{2},{0,0x25,0,0xff,0x94,0x73}};
        struct sk_buff s={.data=&h,.len=1480,.info={.flags=10,.band=1}};
        s.info.control.vif=&vif;
        s.info.control.flags=4;
        struct ieee80211_tx_rate *rate=&s.info.control.rates[0];
        rate->idx=mode==2?7:mode;
        rate->flags=mode==2?3:0;
        awdl_vht80=(mode==3);
        if (awdl_vht80) {
            dev.hal.current_channel=155; dev.hal.current_band_width=2;
            rate->idx=7; rate->flags=20;
        }
        struct rtw_tx_pkt_info p={.rate_id=6,.rate=4,.sn=44,.report=true};
        selected=oversize=early=station=0;
        awdl_release=enable;
        switch(test) {
        case 1:chip.id=3;break; case 2:s.info.flags=8;break;
        case 3:s.info.control.flags=0;break; case 4:s.info.band=0;break;
        case 5:s.info.control.vif=NULL;break; case 6:vif.type=0;break;
        case 7:dev.hal.primary_channel=44;break; case 8:dev.hal.current_channel=149;break;
        case 9:dev.hal.current_band_width=0;break; case 10:p.use_rate=true;break;
        case 11:p.dis_rate_fallback=true;break; case 12:p.ampdu_en=true;break;
        case 13:p.rate=19;break; case 14:p.rate_id=5;break; case 15:p.bw=1;break;
        case 16:s.len=23;break; case 17:h.frame_control=0;break;
        case 18:h.frame_control|=256;break;case 19:h.frame_control|=512;break;
        case 20:h.addr1[0]=1;break;case 21:h.addr2[0]=4;break;case 22:h.addr3[1]=5;break;
        case 23:station=1;break;case 24:rate->idx=2;break;case 25:rate->idx=-1;break;
        case 26:rate->flags|=8;break;
        case 27:p.report=false;break;case 28:s.len=1023;break;
        case 29:s.info.flags=2;break;case 30:s.info.flags|=16;break;
        case 31:s.info.status_data_idr=1;break;case 32:s.info.status_data=1;break;
        case 33:s.tx_flags=1;break;case 34:s.sk=1;break;
        case 35:awdl_vht80=0;break;
        case 36:rate->idx=23;break;
        case 37:rate->flags=3;break;
        case 38:dev.hal.current_channel=151;dev.hal.current_band_width=1;break;
        default:s.len=2986;break;
        }
        u64 started=0;
        struct rtw_tx_pkt_info orig=p;
        bool ok=rtw_usb_awdl_rate(&dev,&p,&s,&started);
        assert(ok==(enable && test==0) && early==ok);
        if ((test>0 && test<27) || test>34) {
            assert(!memcmp(&orig,&p,sizeof(p)) && !started && !selected);
        } else {
            assert(p.use_rate && p.rate==(mode==3?51:mode==2?19:mode==1?11:8));
            assert(p.bw==(mode==3?2:mode==2) && !p.short_gi && !p.dis_rate_fallback);
            if(mode==3) assert(p.rate_id==10);
            assert(selected==orig.report && !!started==orig.report);
            assert(oversize==(test==0));
            assert(p.report==(orig.report && !ok) && p.sn==(ok?0:44));
        }
        cases++;
    }
    printf("%d checks passed\n",cases);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'test'
    subprocess.run(['cc', f'-DMODES={4 if wide else 3}', '-x', 'c', '-O2', '-Wall', '-Werror', '-', '-o', exe],
                   input=program, text=True, check=True)
    subprocess.run([exe], check=True)
