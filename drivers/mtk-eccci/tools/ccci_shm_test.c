// SPDX-License-Identifier: GPL-2.0-only
/*
 * Userspace unit tests for MediaTek CCCI shared-memory ring buffer
 * and AT/SIM channel framing.
 */

#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "ccci_shm.h"

int main(void)
{
	uint8_t backing[128];
	struct ccci_ring_meta meta;
	struct ccci_ring ring;
	struct ccci_header tx_hdr, rx_hdr;
	uint8_t rx_buf[128];
	uint32_t tx_len = 0, rx_len = 0;
	const char *at_pin = "AT+CPIN?\r";
	const char *at_csq = "AT+CSQ\r";
	int rc, i;

	/* 1. Reject invalid capacity */
	if (ccci_ring_init(&ring, &meta, backing, CCCI_HDR_SIZE) != -EINVAL) {
		fprintf(stderr, "FAIL: small ring init should fail\n");
		return 1;
	}

	/* 2. Init valid ring */
	rc = ccci_ring_init(&ring, &meta, backing, sizeof(backing));
	if (rc != 0 || ccci_ring_used(&ring) != 0 ||
	    ccci_ring_free(&ring) != sizeof(backing) - 1U) {
		fprintf(stderr, "FAIL: ring init mismatch\n");
		return 1;
	}

	/* 3. Build AT+CPIN? frame on UART2_AT_TX */
	rc = ccci_build_at_frame(&tx_hdr, 7, at_pin, &tx_len);
	if (rc != 0 || CCCI_GET_CHANNEL(tx_hdr.channel) != CCCI_UART2_TX ||
	    CCCI_GET_SEQ(tx_hdr.channel) != 7 ||
	    strcmp(ccci_ch_name(tx_hdr.channel), "UART2_AT_TX") != 0) {
		fprintf(stderr, "FAIL: AT frame build mismatch\n");
		return 1;
	}

	/* 4. Roundtrip with wraparound over 128-byte ring */
	for (i = 0; i < 20; i++) {
		const char *cmd = (i & 1) ? at_csq : at_pin;

		rc = ccci_build_at_frame(&tx_hdr, (uint16_t)i, cmd, &tx_len);
		if (rc != 0) {
			fprintf(stderr, "FAIL: build iter %d rc=%d\n", i, rc);
			return 1;
		}
		rc = ccci_ring_write_frame(&ring, &tx_hdr, (const uint8_t *)cmd, tx_len);
		if (rc != 0) {
			fprintf(stderr, "FAIL: write iter %d rc=%d\n", i, rc);
			return 1;
		}
		rc = ccci_ring_read_frame(&ring, &rx_hdr, rx_buf, sizeof(rx_buf), &rx_len);
		if (rc != 0 || rx_len != tx_len ||
		    memcmp(rx_buf, cmd, rx_len) != 0 ||
		    CCCI_GET_SEQ(rx_hdr.channel) != (uint32_t)i) {
			fprintf(stderr, "FAIL: read iter %d rc=%d\n", i, rc);
			return 1;
		}
	}

	/* 5. Empty read returns -EAGAIN */
	if (ccci_ring_read_frame(&ring, &rx_hdr, rx_buf, sizeof(rx_buf), &rx_len) != -EAGAIN) {
		fprintf(stderr, "FAIL: empty read should return -EAGAIN\n");
		return 1;
	}

	/* 6. Fill until -ENOSPC and verify dropped counter increments */
	for (i = 0; i < 10; i++) {
		rc = ccci_build_at_frame(&tx_hdr, (uint16_t)i, at_pin, &tx_len);
		if (rc != 0)
			return 1;
		rc = ccci_ring_write_frame(&ring, &tx_hdr, (const uint8_t *)at_pin, tx_len);
		if (rc == -ENOSPC)
			break;
		if (rc != 0) {
			fprintf(stderr, "FAIL: fill write rc=%d\n", rc);
			return 1;
		}
	}
	if (meta.dropped == 0) {
		fprintf(stderr, "FAIL: expected dropped > 0 on full ring\n");
		return 1;
	}

	/* 7. Reject mismatched hdr->data[1] length */
	tx_hdr.data[1] += 4;
	if (ccci_ring_write_frame(&ring, &tx_hdr, (const uint8_t *)at_pin, tx_len) != -EINVAL) {
		fprintf(stderr, "FAIL: mismatched hdr len should return -EINVAL\n");
		return 1;
	}

	printf("PASS: all 7 ccci_shm ring-buffer & AT framing tests passed\n");
	return 0;
}
