/* SPDX-License-Identifier: GPL-2.0-only */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
#include "awdl-ack-frame.h"

/* A synthetic filin return frame with an IPv6/TCP ACK from local 8771. */
static const struct awdl_ack_flow flow = {
	.local_mac = { 0x02, 0, 0, 0, 0, 1 },
	.peer_mac = { 0x02, 0, 0, 0, 0, 2 },
	.local_ip = { 0xfe, 0x80, [15] = 1 },
	.peer_ip = { 0xfe, 0x80, [15] = 2 },
	.remote_port = 40000,
};

enum { IP = 40, TCP = 80 };

static void make_ack(u8 *frame, unsigned int tcp_len)
{
	static const u8 bssid[] = { 0x00, 0x25, 0x00, 0xff, 0x94, 0x73 };
	static const u8 snap_awdl[] = {
		0xaa, 0xaa, 0x03, 0x00, 0x17, 0xf2, 0x08, 0x00,
		0x03, 0x04, 0x12, 0x34, 0x00, 0x00, 0x86, 0xdd,
	};

	memset(frame, 0, TCP + tcp_len);
	frame[0] = 0x08;
	memcpy(frame + 4, flow.peer_mac, 6);
	memcpy(frame + 10, flow.local_mac, 6);
	memcpy(frame + 16, bssid, sizeof(bssid));
	frame[22] = 0x30;
	memcpy(frame + 24, snap_awdl, sizeof(snap_awdl));
	frame[IP] = 0x60;
	frame[IP + 5] = tcp_len;
	frame[IP + 6] = 6;
	memcpy(frame + IP + 8, flow.local_ip, 16);
	memcpy(frame + IP + 24, flow.peer_ip, 16);
	frame[TCP] = 8771 >> 8;
	frame[TCP + 1] = 8771 & 0xff;
	frame[TCP + 2] = flow.remote_port >> 8;
	frame[TCP + 3] = flow.remote_port & 0xff;
	frame[TCP + 12] = (tcp_len / 4) << 4;
	frame[TCP + 13] = 0x10;
}

int main(void)
{
	static const struct {
		unsigned int offset;
		u8 value;
	} rejected[] = {
		{ 0, 0x88 }, { 0, 0x48 }, { 0, 0xd0 }, /* QoS, null, action */
		{ 1, 0x01 }, { 1, 0x04 }, { 1, 0x40 }, { 22, 0x31 },
		{ 9, 1 }, { 15, 2 }, { 21, 0x72 }, /* peer, local, BSSID */
		{ 24, 0 }, { 29, 0 }, { 32, 0 }, { 36, 1 }, { 39, 0 },
		{ IP, 0x40 }, { IP + 4, 1 }, { IP + 5, 21 },
		{ IP + 6, 17 }, { IP + 6, 44 }, { IP + 6, 60 },
		{ IP + 23, 3 }, { IP + 39, 3 },
		{ TCP, 0 }, { TCP + 3, 0 }, { TCP + 12, 0x51 }, { TCP + 12, 0x60 },
		{ TCP + 13, 0 }, { TCP + 13, 0x11 }, { TCP + 13, 0x12 },
		{ TCP + 13, 0x14 }, { TCP + 13, 0x18 }, { TCP + 13, 0x30 },
	};
	u8 frame[AWDL_ACK_MAX_LEN + 1] = {};

	for (unsigned int len = AWDL_ACK_MIN_LEN; len <= AWDL_ACK_MAX_LEN; len += 4) {
		make_ack(frame, len - TCP);
		assert(awdl_ack_frame(frame, len, &flow));
		frame[1] = 0x08; /* Retry */
		frame[TCP + 13] = 0xd0; /* ACK, ECE, CWR */
		assert(awdl_ack_frame(frame, len, &flow));
	}

	for (unsigned int len = 1; len < AWDL_ACK_MIN_LEN; len++) {
		u8 *short_frame = malloc(len);

		assert(short_frame);
		memcpy(short_frame, frame, len);
		assert(!awdl_ack_frame(short_frame, len, &flow));
		free(short_frame);
	}
	assert(!awdl_ack_frame(NULL, 0, &flow));
	assert(!awdl_ack_frame(frame, sizeof(frame), &flow));

	make_ack(frame, 20);
	assert(!awdl_ack_frame(frame, AWDL_ACK_MIN_LEN + 1, &flow));
	frame[IP + 5]++;
	assert(!awdl_ack_frame(frame, AWDL_ACK_MIN_LEN + 1, &flow));

	for (size_t i = 0; i < sizeof(rejected) / sizeof(rejected[0]); i++) {
		make_ack(frame, 20);
		assert(frame[rejected[i].offset] != rejected[i].value);
		frame[rejected[i].offset] = rejected[i].value;
		assert(!awdl_ack_frame(frame, AWDL_ACK_MIN_LEN, &flow));
	}
	puts("mac80211 AWDL ACK frame tests passed");
}
