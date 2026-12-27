"""Compile and exercise the actual queue-stop accountant with a fake clock."""

from pathlib import Path
import subprocess
import sys
import tempfile


def run_stop_accounting(source: Path, build: Path) -> None:
    kernel_source = (source / "awdl-ack-queues.c").read_text()
    start = kernel_source.index("static void awdl_ack_update_stops(")
    end = kernel_source.index("\n}\n", start) + len("\n}\n")
    function = kernel_source[start:end]

    harness = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint64_t u64;
typedef int spinlock_t;

enum { DRIVER, PS, OFFCHANNEL, IEEE80211_QUEUE_STOP_REASONS };
#define CONFIG_MAC80211_DEBUGFS
#define BIT(bit) (1UL << (bit))
#define for_each_set_bit(bit, mask, max) \
    for ((bit) = 0; (bit) < (max); ++(bit)) \
        if ((*(mask)) & BIT(bit))
#include "awdl-ack-queues.h"
""" + function + r"""

int main(void)
{
    struct awdl_ack_stats stats = {};

    /* Arm while already stopped for power save. A repeat is not a new stop. */
    awdl_ack_update_stops(&stats, BIT(PS), 100);
    awdl_ack_update_stops(&stats, BIT(PS), 200);
    assert(stats.stop_mask == BIT(PS));
    assert(stats.stop_count[PS] == 1);
    assert(stats.stop_since_ns[PS] == 100);

    /* Driver stop overlaps PS; ending one reason does not end the other. */
    awdl_ack_update_stops(&stats, BIT(PS) | BIT(DRIVER), 300);
    awdl_ack_update_stops(&stats, BIT(DRIVER), 1100);
    assert(stats.stop_mask == BIT(DRIVER));
    assert(stats.stop_ns[PS] == 1000);
    assert(stats.stop_ns[DRIVER] == 0);

    /* A second PS interval and an offchannel interval before disarming. */
    awdl_ack_update_stops(&stats, BIT(PS) | BIT(DRIVER), 1200);
    awdl_ack_update_stops(&stats, BIT(PS) | BIT(OFFCHANNEL), 1250);
    awdl_ack_update_stops(&stats, 0, 1300);
    awdl_ack_update_stops(&stats, 0, 1500);
    assert(stats.stop_mask == 0);
    assert(stats.stop_count[PS] == 2 && stats.stop_ns[PS] == 1100);
    assert(stats.stop_count[DRIVER] == 1 && stats.stop_ns[DRIVER] == 950);
    assert(stats.stop_count[OFFCHANNEL] == 1 && stats.stop_ns[OFFCHANNEL] == 50);
    return 0;
}
"""
    with tempfile.TemporaryDirectory(dir=build) as directory:
        binary = Path(directory) / "test-stops"
        subprocess.run(
            ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
             "-fsanitize=undefined", "-fsanitize-undefined-trap-on-error",
             "-I", str(source), "-x", "c", "-o", str(binary), "-"],
            input=harness,
            text=True,
            check=True,
        )
        subprocess.run([binary], check=True)
    print("mac80211 AWDL ACK queue-stop tests passed")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(f"usage: {sys.argv[0]} MAC80211_SOURCE_DIR BUILD_DIR")
    run_stop_accounting(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
