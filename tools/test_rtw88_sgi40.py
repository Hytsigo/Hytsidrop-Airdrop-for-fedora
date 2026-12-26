"""Exercise built C guard and selector offline, with mocked kernel state."""
from pathlib import Path
import subprocess
import tempfile
import unittest


BASE = Path(__file__).resolve().parents[1] / 'target/diagnostico/rtw88-usb-release-sgi40'


@unittest.skipUnless(BASE.is_dir(), 'build first: bash tools/build_rtw88_sgi40.sh')
class Sgi40(unittest.TestCase):
    def test_debugfs_names_private_capability(self):
        debugfs = (BASE / 'mac80211/net/mac80211/debugfs_sta.c').read_text()
        self.assertIn('FLAG(AWDL_SGI40)', debugfs)

    def test_selector(self):
        ibss = (BASE / 'mac80211/net/mac80211/ibss.c').read_text()
        tx = (BASE / 'rtw88/drivers/net/wireless/realtek/rtw88/tx.c').read_text()
        guard = ibss[ibss.index('if (data[0] == 3 && oper->width'):ibss.index(
            'set_sta_flag(sta, WLAN_STA_IBSS_EXPLICIT);', ibss.index('WLAN_STA_AWDL_SGI40'))]
        start = tx.index('static void rtw_awdl_ba_select_ht40(')
        selector = tx[start:tx.index('\n}', start) + 2]
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'test'
            code = HARNESS.replace('@guard', guard).replace('@selector', selector)
            subprocess.run(['cc', '-Wall', '-Werror', '-x', 'c', '-', '-o', binary],
                           input=code, text=True, check=True)
            subprocess.run([binary], check=True)


HARNESS = r'''
#include <assert.h>
#include <stdbool.h>
#define BIT(n) (1u << (n))
#define READ_ONCE(x) (x)
#define atomic64_inc(x) (++*(x))
#define IEEE80211_SKB_CB(s) (&(s)->cb)
#define set_sta_flag(s,flag) ((s)->eligible = true)
#define ieee80211_awdl_ba_sgi40(s) ((s)->eligible)
#define ieee80211_awdl_ba_txq_operational(q,s) ((q)->ba)
enum { IEEE80211_HT_CAP_SGI_40=64, IEEE80211_HT_CAP_SUP_WIDTH_20_40=2,
       IEEE80211_HT_MCS_TX_DEFINED=1, IEEE80211_TX_CTL_TX_OFFCHAN=1,
       IEEE80211_TX_CTRL_RATE_INJECT=1, NL80211_CHAN_WIDTH_40=2,
       IEEE80211_STA_RX_BW_40=1, RTW_CHANNEL_WIDTH_40=1, DESC_RATEMCS7=19 };
struct ieee80211_sta_ht_cap { int ht_supported, cap; struct { int rx_mask[1], tx_params; } mcs; };
struct peer { bool eligible; struct { struct ieee80211_sta_ht_cap ht_cap; int bandwidth, rx_nss; } deflink; };
struct vif { struct { int csa_active; } bss_conf; };
struct ieee80211_txq { struct peer *sta; struct vif *vif; bool ba; };
struct ieee80211_tx_info { int flags; struct { int flags; } control; };
struct sk_buff { struct ieee80211_tx_info cb; };
struct rtw_hal { int primary_channel, current_channel, current_band_width; };
struct rtw_dev {
    struct rtw_hal hal;
    struct { struct { int nss, bw; } hw_cap; } efuse;
    struct { int ht40_considered, ht40_skip_ba, ht40_skip_channel, ht40_skip_caps,
                 ht40_skip_rate, ht40_selected, sgi40_eligible, sgi40_selected, sgi40_skip_caps; } awdl_ba;
};
struct rtw_tx_pkt_info { int ampdu_en, bw, qsel, rate, use_rate, dis_rate_fallback,
                             awdl_sgi40_selected, short_gi, awdl_ht40_selected; };
bool awdl_ba_ht40_mcs7, awdl_ba_sgi40;
@selector
int main(void) {
    for (int i=0; i<20; i++) {
        unsigned char tlv[] = {0,0,0x6f,0,0x1f,0xff,0xff,0,0}, data[]={3};
        int cap=tlv[2] | (tlv[3]<<8);
        struct {int width, center_freq1;} channel={2,5755}, *oper=&channel;
        struct ieee80211_sta_ht_cap own_cap={.cap=66,.mcs.tx_params=1};
        struct ieee80211_sta_ht_cap ht={.ht_supported=1,.cap=2,.mcs.rx_mask={tlv[5]}};
        struct peer peer={.deflink={.bandwidth=1,.rx_nss=1}}, *sta=&peer;
        struct vif vif={0};
        struct ieee80211_txq q={sta,&vif,true};
        struct sk_buff skb={0};
        struct rtw_dev dev={.hal={149,151,1},.efuse.hw_cap={1,2}};
        struct rtw_tx_pkt_info pkt={.ampdu_en=1,.bw=1,.qsel=3};
        awdl_ba_sgi40=awdl_ba_ht40_mcs7=true;
        switch (i) {
        case 1: awdl_ba_sgi40=false; break;
        case 2: data[0]=2; break;
        case 3: cap &= ~64; break; /* SGI20 alone */
        case 4: own_cap.cap=2; break;
        case 5: own_cap.mcs.tx_params=3; break;
        case 6: oper->width=1; break;
        case 7: oper->center_freq1=5735; break;
        case 8: dev.efuse.hw_cap.bw=1; break;
        case 9: dev.efuse.hw_cap.nss=2; break;
        case 10: peer.deflink.rx_nss=2; break;
        case 11: peer.deflink.bandwidth=0; break;
        case 12: vif.bss_conf.csa_active=1; break;
        case 13: q.ba=false; break;
        case 14: pkt.ampdu_en=0; break;
        case 15: ht.mcs.rx_mask[0]=127; break;
        case 16: dev.hal.current_channel=149; break;
        case 17: skb.cb.flags=1; break;
        case 18: skb.cb.control.flags=1; break;
        case 19: awdl_ba_ht40_mcs7=false; break;
        }
        @guard
        peer.deflink.ht_cap=ht;
        rtw_awdl_ba_select_ht40(&dev,&q,&skb,&pkt);
        assert(pkt.short_gi==(i==0) && pkt.awdl_sgi40_selected==(i==0));
        assert(dev.awdl_ba.sgi40_selected==(i==0));
        assert(dev.awdl_ba.sgi40_eligible==(i<2));
        assert(dev.awdl_ba.sgi40_skip_caps==(i>=2 && i<13));
        assert(pkt.awdl_ht40_selected==(i<13));
        if (i<13) assert(pkt.rate==DESC_RATEMCS7 && pkt.use_rate && !pkt.dis_rate_fallback);
    }
}
'''

if __name__ == '__main__':
    unittest.main()
