/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * MediaTek MT6785 (begonia) CCCI Stage-2 Shared-Memory Framing & Channels
 *
 * Implements the standard 16-byte CCCI header, MT6785 channel map
 * (including UART2 AT/SIM channels), and a lock-free single-producer /
 * single-consumer shared-memory ring buffer.
 *
 * Works identically in both Linux kernel space (mtk_eccci.ko) and userspace
 * (tools/ccci_shm_test) so protocol logic is unit-tested in CI.
 */

#ifndef _CCCI_SHM_H
#define _CCCI_SHM_H

#ifdef __KERNEL__
#include <linux/types.h>
#include <linux/limits.h>
#include <asm/barrier.h>
#else
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#endif

/* Standard MediaTek CCCI header (16 bytes, little-endian on wire) */
#define CCCI_HDR_SIZE			16U
#define CCCI_MAX_PAYLOAD_SIZE		3584U
#define CCCI_MAX_FRAME_SIZE		(CCCI_HDR_SIZE + CCCI_MAX_PAYLOAD_SIZE)

/* Standard CCCI logical channels for MD1 (verified against omnipha mtk-ccci-hs.h) */
enum ccci_ch {
	CCCI_CONTROL_RX		= 0,
	CCCI_CONTROL_TX		= 1,
	CCCI_SYSTEM_RX		= 2,
	CCCI_SYSTEM_TX		= 3,
	CCCI_PCM_RX		= 4,
	CCCI_PCM_TX		= 5,
	CCCI_UART1_RX		= 6,	/* META / MD logger */
	CCCI_UART1_TX		= 8,
	CCCI_UART2_RX		= 10,	/* Primary AT / SIM channel */
	CCCI_UART2_TX		= 12,
	CCCI_FS_RX		= 14,	/* NVRAM filesystem proxy */
	CCCI_FS_TX		= 15,
	CCCI_RPC_RX		= 32,
	CCCI_RPC_TX		= 33,
	CCCI_MD_LOG_RX		= 42,
	CCCI_MD_LOG_TX		= 43,
	CCCI_MAX_CH_NUM		= 128,
};

/*
 * Wire layout of the 16-byte CCCI header:
 *   data[0]  : user data / magic (0xFFFFFFFF for control packets)
 *   data[1]  : total packet length (including 16-byte header)
 *   channel  : lower 16 bits = channel ID, upper 16 bits = seq/flags
 *   reserved : channel-specific payload parameter / message ID
 */
struct ccci_header {
	uint32_t data[2];
	uint32_t channel;
	uint32_t reserved;
} __attribute__((packed));

#define CCCI_STATIC_ASSERT(cond, msg) _Static_assert(cond, msg)
CCCI_STATIC_ASSERT(sizeof(struct ccci_header) == CCCI_HDR_SIZE,
		   "struct ccci_header must be exactly 16 bytes");

/* Helper macros for channel/sequence packing */
#define CCCI_CH_MASK			0x0000FFFFU
#define CCCI_SEQ_SHIFT			16U
#define CCCI_MAKE_CHANNEL(ch, seq)	(((uint32_t)(ch) & CCCI_CH_MASK) | \
					 (((uint32_t)(seq) & 0xFFFFU) << CCCI_SEQ_SHIFT))
#define CCCI_GET_CHANNEL(raw)		((raw) & CCCI_CH_MASK)
#define CCCI_GET_SEQ(raw)		(((raw) >> CCCI_SEQ_SHIFT) & 0xFFFFU)

/*
 * Shared-memory SPSC ring buffer descriptor.
 * Designed to live in AP/MD shared memory (e.g. mblock-20-ap_md_nc_smem)
 * or in heap memory during userspace/CI testing.
 */
struct ccci_ring_meta {
	uint32_t read_idx;
	uint32_t write_idx;
	uint32_t size;		/* byte capacity of data area (must be > 16) */
	uint32_t dropped;	/* count of frames dropped due to full ring */
};

struct ccci_ring {
	struct ccci_ring_meta *meta;
	uint8_t               *buf;
	uint32_t               capacity;
};

int ccci_ring_init(struct ccci_ring *ring, struct ccci_ring_meta *meta,
		   uint8_t *buf, uint32_t capacity);
uint32_t ccci_ring_used(const struct ccci_ring *ring);
uint32_t ccci_ring_free(const struct ccci_ring *ring);

/*
 * Push/pop a single CCCI frame (16-byte header + payload).
 * Header length field (hdr->data[1]) must be in [16, CCCI_MAX_FRAME_SIZE].
 */
int ccci_ring_write_frame(struct ccci_ring *ring, const struct ccci_header *hdr,
			  const uint8_t *payload, uint32_t payload_len);
int ccci_ring_read_frame(struct ccci_ring *ring, struct ccci_header *hdr_out,
			 uint8_t *payload_out, uint32_t payload_cap,
			 uint32_t *payload_len_out);

/* Build a standard AT command frame targeting CCCI_UART2_TX */
int ccci_build_at_frame(struct ccci_header *hdr, uint16_t seq,
			const char *at_cmd, uint32_t *payload_len_out);

/* Human-readable channel name */
const char *ccci_ch_name(uint32_t ch);

/*
 * Stage-2 md1img load-plan validator (read-only):
 * verifies that required boot sections (md1rom, md1drdi, md1dsp) fit inside
 * mblock-19-md_mem_usage without writing anything to hardware memory.
 */
struct ccci_load_plan {
	uint64_t mem_base;
	uint64_t mem_size;
	uint64_t required_bytes;
	uint32_t boot_section_count;
	bool     has_md1rom;
	bool     has_md1drdi;
	bool     has_md1dsp;
	bool     fits_in_reserved_mem;
};

#ifdef __KERNEL__
#include "mtk_eccci.h"
int eccci_build_load_plan(const struct eccci_md_image_info *img,
			  uint64_t mem_base, uint64_t mem_size,
			  struct ccci_load_plan *plan);
#endif

#endif /* _CCCI_SHM_H */
