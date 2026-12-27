/* SPDX-License-Identifier: GPL-2.0 OR BSD-3-Clause */
/* Compile in userspace against the exact parser from the patched tree. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
#include "awdl_rx_ack.h"

enum { IP = 40, TCP = 80, ACK = 100, MAX_ACK = 140 };

static const struct rtw_awdl_rx_ack_flow flow = {
	.monitor_ifindex = 5,
	.local_mac = { 0x02, 0x11, 0x22, 0x33, 0x44, 0x55 },
	.peer_mac = { 0x06, 0x12, 0x23, 0x34, 0x45, 0x56 },
	.local_ip = { 0xfe, 0x80, [15] = 1 },
	.peer_ip = { 0xfe, 0x80, [15] = 2 },
	.remote_port = 52193,
};

static void make_ack(u8 *frame, unsigned int tcp_len)
{
	static const u8 awdl_header[] = {
		0xaa, 0xaa, 0x03, 0x00, 0x17, 0xf2, 0x08, 0x00,
		0x03, 0x04, 0x78, 0x56, 0x00, 0x00, 0x86, 0xdd,
	};
	static const u8 bssid[] = { 0x00, 0x25, 0x00, 0xff, 0x94, 0x73 };

	memset(frame, 0, MAX_ACK + 1);
	frame[0] = 0x08;
	memcpy(frame + 4, flow.peer_mac, 6);
	memcpy(frame + 10, flow.local_mac, 6);
	memcpy(frame + 16, bssid, 6);
	frame[22] = 0x30;
	memcpy(frame + 24, awdl_header, sizeof(awdl_header));
	frame[IP] = 0x60;
	frame[IP + 5] = tcp_len;
	frame[IP + 6] = 6;
	frame[IP + 7] = 64;
	memcpy(frame + IP + 8, flow.local_ip, 16);
	memcpy(frame + IP + 24, flow.peer_ip, 16);
	frame[TCP] = 0x22;
	frame[TCP + 1] = 0x43;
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
		{ 0, 0x88 }, { 0, 0x48 }, { 0, 0xd0 }, { 0, 0x09 }, /* QoS, null, action, version */
		{ 1, 0x01 }, { 1, 0x02 }, { 1, 0x04 }, { 1, 0x40 }, { 1, 0x80 },
		{ 4, 0xff }, { 5, 0xca }, { 10, 0x06 }, { 16, 0x01 }, { 22, 0x31 },
		{ 24, 0 }, { 28, 0 }, { 32, 0 }, { 36, 1 }, { 38, 0x08 }, { 39, 0x00 },
		{ IP, 0x40 }, { IP + 4, 1 }, { IP + 5, 19 }, { IP + 5, 21 },
		{ IP + 6, 17 }, { IP + 6, 44 }, { IP + 6, 60 }, /* UDP, fragment, extension */
		{ IP + 23, 3 }, { IP + 39, 4 },
		{ TCP, 0 }, { TCP + 1, 0 }, { TCP + 2, 0 }, { TCP + 3, 0 },
		{ TCP + 12, 0x40 }, { TCP + 12, 0x60 }, { TCP + 12, 0x51 },
		{ TCP + 13, 0x00 }, { TCP + 13, 0x11 }, { TCP + 13, 0x12 },
		{ TCP + 13, 0x14 }, { TCP + 13, 0x18 }, { TCP + 13, 0x30 },
	};
	u8 frame[MAX_ACK + 1];
	unsigned int len;
	size_t i;

	for (len = ACK; len <= MAX_ACK; len += 4) {
		make_ack(frame, len - TCP);
		assert(rtw_awdl_rx_ack_frame(frame, len, &flow));
		frame[1] = 0x08;
		frame[TCP + 13] = 0xd0;
		assert(rtw_awdl_rx_ack_frame(frame, len, &flow));
	}
	make_ack(frame, ACK - TCP);
	for (len = 0; len < ACK; len++)
		assert(!rtw_awdl_rx_ack_frame(frame, len, &flow));
	assert(!rtw_awdl_rx_ack_frame(frame, sizeof(frame), &flow));
	/* ACK with one byte of TCP data, then one byte past IPv6's declared size. */
	frame[IP + 5]++;
	assert(!rtw_awdl_rx_ack_frame(frame, ACK + 1, &flow));
	frame[IP + 5]--;
	assert(!rtw_awdl_rx_ack_frame(frame, ACK + 1, &flow));

	for (i = 0; i < sizeof(rejected) / sizeof(rejected[0]); i++) {
		make_ack(frame, ACK - TCP);
		assert(frame[rejected[i].offset] != rejected[i].value);
		frame[rejected[i].offset] = rejected[i].value;
		assert(!rtw_awdl_rx_ack_frame(frame, ACK, &flow));
	}
	puts("rtw88 AWDL TCP ACK frame tests passed");
	return 0;
}
