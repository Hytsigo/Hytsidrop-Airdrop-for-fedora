"""Exercise the built tree's C policy and USB paths without loading a module."""
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
base = root / 'target/diagnostico' / (sys.argv[1] if len(sys.argv) > 1 else 'rtw88-usb-release')
driver = base / 'rtw88/drivers/net/wireless/realtek/rtw88'
tx = (driver / 'tx.c').read_text()
usb = (driver / 'usb.c').read_text()
subprocess.run(['git', 'apply', '--check', '-R', '--directory=' + str((base / 'rtw88').relative_to(root)),
                'patches/rtw88-awdl-ba-usb-release.patch'], cwd=root, check=True)
symbol = 'rtw_core_init_awdl_ba_usb_release'
for name, kind in [('core', 'T'), ('usb', 'U')]:
    table = subprocess.check_output(['nm', driver / f'rtw88_{name}.ko'], text=True)
    assert f' {kind} {symbol}\n' in table

policy = tx[tx.index('static void rtw_awdl_txq_report('):tx.index('static int rtw_txq_push_skb(')]
complete = usb[usb.index('/* enqueue to wait for tx report */'):usb.index('if (rtwdev->awdl_ba.report_diag)', usb.index('/* enqueue to wait for tx report */'))]
tag = usb[usb.index('tx_data->sn = pkt_info->sn;'):usb.index('\n\n', usb.index('tx_data->sn = pkt_info->sn;'))]
assert tx.count('rtw_tx_pkt_info_update(rtwdev,') == 2
assert tx.index('rtw_awdl_ba_select_ht40(rtwdev,') < tx.index('rtw_awdl_txq_report(rtwdev,') < tx.rindex('rtw_hci_tx_write(rtwdev,')

source = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#define IEEE80211_TX_CTL_REQ_TX_STATUS 1
#define IEEE80211_TX_CTL_NO_ACK 2
#define SKBTX_ANY_TSTAMP 4
#define IEEE80211_SKB_CB(s) (&(s)->info)
#define skb_shinfo(s) (s)
#define atomic64_inc(p) (++*(p))
#define atomic64_add(n,p) (*(p) += (n))
#define sock_wfree 1
#define sk_requests_wifi_status(sk) ((sk) == 2)
#define rtw_awdl_ba_match(dev,s,off) ((s)->match)
#define ieee80211_free_txskb(hw,s) (++(s)->freed)
#define rtw_tx_report_enable(dev,p) ((p)->sn = 4)
struct ieee80211_tx_info { int flags, status_data_idr, status_data; };
struct sk_buff { struct ieee80211_tx_info info; int sk, tx_flags, destructor, truesize, freed, match; };
struct rtw_dev { struct { int usb_release_selected, usb_sock_owned, usb_sock_truesize,
                              usb_release_err, usb_released; } awdl_ba; };
struct rtw_tx_pkt_info { bool awdl_ht40_selected, awdl_usb_release; int sn; };
static bool awdl_ba_usb_release;
''' + policy + r'''
int main(void) {
    int cases = 0;
    for (int i = 0; i < 1024; ++i) for (int fault = 0; fault < 3; ++fault) {
        struct rtw_dev dev = {}, *rtwdev = &dev;
        struct sk_buff s = {.match=1, .sk=(i&128)?2:1, .destructor=!(i&256),
                            .truesize=3072, .tx_flags=(i&64)?4:0}, *skb = &s;
        struct ieee80211_tx_info *info = &s.info;
        struct rtw_tx_pkt_info pkt = {.awdl_ht40_selected=!!(i&2)}, *pkt_info = &pkt;
        struct { int sn; bool awdl_usb_release; } data = {99,true}, *tx_data = &data;
        struct { int status, actual_length, transfer_buffer_length; } u = {fault==1,32-(fault==2),32}, *urb = &u;
        awdl_ba_usb_release = i&1;
        info->flags = (i >> 2) & 3;
        info->status_data_idr = i&16;
        info->status_data = i&32;
        if (i&512) s.sk = 0;
        bool requested = i&4;
        bool release = (i & ((i&512)?127:255)) == 7;
        rtw_awdl_txq_report(rtwdev, skb, pkt_info);
''' + tag + r'''
        assert(data.sn == (requested && !release ? 4 : 0));
        assert(data.awdl_usb_release == release);
        assert(dev.awdl_ba.usb_release_selected == release);
        int queued = 0, stock_ack_path = 0;
        do {
''' + complete + r'''
                ++queued; continue;
            }
            ++stock_ack_path;
        } while (0);
        assert(s.freed == release && queued == (requested && !release));
        assert(stock_ack_path == !requested);
        assert(dev.awdl_ba.usb_released == (release && !fault));
        assert(dev.awdl_ba.usb_release_err == (release && fault));
        assert(dev.awdl_ba.usb_sock_owned == (requested && !(i&768)));
        assert(dev.awdl_ba.usb_sock_truesize == 3072 * dev.awdl_ba.usb_sock_owned);
        cases++;
    }
    printf("%d simulated policy/completion cases OK\n", cases);
    /* Synthetic replay: counts from docs/rtw88-ba-tx.md; no RF timing. */
    for (int enabled = 0; enabled <= 1; ++enabled) {
        struct rtw_dev dev = {};
        int reports = 0;
        awdl_ba_usb_release = enabled;
        for (int i = 0; i < 24553; ++i) {
            struct sk_buff s = {.info.flags = IEEE80211_TX_CTL_REQ_TX_STATUS, .sk = 1};
            struct rtw_tx_pkt_info pkt = {.awdl_ht40_selected = i != 0};
            rtw_awdl_txq_report(&dev, &s, &pkt);
            reports += !!pkt.sn;
        }
        assert(reports == (enabled ? 1 : 24553));
        assert(reports + dev.awdl_ba.usb_release_selected == 24553);
        printf("simulated release=%d: %d reports, %d selected\n", enabled, reports,
               dev.awdl_ba.usb_release_selected);
    }
}
'''
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'check'
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', '-x', 'c', '-', '-o', exe],
                   input=source, text=True, check=True)
    subprocess.run([exe], check=True)
