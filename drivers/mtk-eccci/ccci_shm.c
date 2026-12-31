// SPDX-License-Identifier: GPL-2.0-only
/*
 * MediaTek MT6785 (begonia) CCCI Stage-2 Shared-Memory Ring Buffer
 *
 * Strictly bounds-checked, lock-free SPSC ring buffer implementing the
 * 16-byte CCCI frame format and AT/SIM channel framing helper.
 * Compiles identically in kernel space and userspace CI tests.
 */

#ifdef __KERNEL__
#include <linux/errno.h>
#include <linux/string.h>
#include <asm/barrier.h>
#define CCCI_RMB() smp_rmb()
#define CCCI_WMB() smp_wmb()
#define CCCI_READ_ONCE(x)  READ_ONCE(x)
#define CCCI_WRITE_ONCE(x, v) WRITE_ONCE(x, v)
#else
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define CCCI_RMB() __atomic_thread_fence(__ATOMIC_ACQUIRE)
#define CCCI_WMB() __atomic_thread_fence(__ATOMIC_RELEASE)
#define CCCI_READ_ONCE(x)  __atomic_load_n(&(x), __ATOMIC_RELAXED)
#define CCCI_WRITE_ONCE(x, v) __atomic_store_n(&(x), (v), __ATOMIC_RELAXED)
#endif

#include "ccci_shm.h"

static void ring_copy_in(struct ccci_ring *ring, uint32_t pos,
			 const uint8_t *src, uint32_t len)
{
	uint32_t first;

	if (len == 0)
		return;
	first = ring->capacity - pos;
	if (first >= len) {
		memcpy(ring->buf + pos, src, len);
	} else {
		memcpy(ring->buf + pos, src, first);
		memcpy(ring->buf, src + first, len - first);
	}
}

static void ring_copy_out(const struct ccci_ring *ring, uint32_t pos,
			  uint8_t *dst, uint32_t len)
{
	uint32_t first;

	if (len == 0)
		return;
	first = ring->capacity - pos;
	if (first >= len) {
		memcpy(dst, ring->buf + pos, len);
	} else {
		memcpy(dst, ring->buf + pos, first);
		memcpy(dst + first, ring->buf, len - first);
	}
}

static uint32_t ring_advance(uint32_t pos, uint32_t delta, uint32_t cap)
{
	pos += delta;
	if (pos >= cap)
		pos -= cap;
	return pos;
}

int ccci_ring_init(struct ccci_ring *ring, struct ccci_ring_meta *meta,
		   uint8_t *buf, uint32_t capacity)
{
	if (!ring || !meta || !buf || capacity <= CCCI_HDR_SIZE)
		return -EINVAL;

	meta->read_idx = 0;
	meta->write_idx = 0;
	meta->size = capacity;
	meta->dropped = 0;

	ring->meta = meta;
	ring->buf = buf;
	ring->capacity = capacity;
	return 0;
}

uint32_t ccci_ring_used(const struct ccci_ring *ring)
{
	uint32_t r, w;

	if (!ring || !ring->meta || ring->capacity == 0)
		return 0;
	r = CCCI_READ_ONCE(ring->meta->read_idx);
	w = CCCI_READ_ONCE(ring->meta->write_idx);
	if (r >= ring->capacity || w >= ring->capacity)
		return ring->capacity;
	if (w >= r)
		return w - r;
	return ring->capacity - (r - w);
}

uint32_t ccci_ring_free(const struct ccci_ring *ring)
{
	uint32_t used;

	if (!ring || !ring->meta || ring->capacity == 0)
		return 0;
	used = ccci_ring_used(ring);
	/* Keep 1 byte sentinel to distinguish full vs empty */
	if (used >= ring->capacity - 1U)
		return 0;
	return (ring->capacity - 1U) - used;
}

int ccci_ring_write_frame(struct ccci_ring *ring, const struct ccci_header *hdr,
			  const uint8_t *payload, uint32_t payload_len)
{
	uint32_t total_len, w;

	if (!ring || !ring->meta || !hdr)
		return -EINVAL;
	if (payload_len > 0 && !payload)
		return -EINVAL;
	if (payload_len > CCCI_MAX_PAYLOAD_SIZE)
		return -EMSGSIZE;

	total_len = CCCI_HDR_SIZE + payload_len;
	if (hdr->data[1] != total_len)
		return -EINVAL;
	if (ccci_ring_free(ring) < total_len) {
		CCCI_WRITE_ONCE(ring->meta->dropped,
				CCCI_READ_ONCE(ring->meta->dropped) + 1U);
		return -ENOSPC;
	}

	w = CCCI_READ_ONCE(ring->meta->write_idx);
	if (w >= ring->capacity)
		return -EIO;

	ring_copy_in(ring, w, (const uint8_t *)hdr, CCCI_HDR_SIZE);
	w = ring_advance(w, CCCI_HDR_SIZE, ring->capacity);
	if (payload_len > 0) {
		ring_copy_in(ring, w, payload, payload_len);
		w = ring_advance(w, payload_len, ring->capacity);
	}

	CCCI_WMB();
	CCCI_WRITE_ONCE(ring->meta->write_idx, w);
	return 0;
}

int ccci_ring_read_frame(struct ccci_ring *ring, struct ccci_header *hdr_out,
			 uint8_t *payload_out, uint32_t payload_cap,
			 uint32_t *payload_len_out)
{
	uint32_t used, r, total_len, payload_len;
	struct ccci_header hdr;

	if (!ring || !ring->meta || !hdr_out || !payload_len_out)
		return -EINVAL;

	used = ccci_ring_used(ring);
	if (used < CCCI_HDR_SIZE)
		return -EAGAIN;

	CCCI_RMB();
	r = CCCI_READ_ONCE(ring->meta->read_idx);
	if (r >= ring->capacity)
		return -EIO;

	ring_copy_out(ring, r, (uint8_t *)&hdr, CCCI_HDR_SIZE);
	total_len = hdr.data[1];
	if (total_len < CCCI_HDR_SIZE || total_len > CCCI_MAX_FRAME_SIZE ||
	    total_len > used)
		return -EBADMSG;

	payload_len = total_len - CCCI_HDR_SIZE;
	if (payload_len > payload_cap || (payload_len > 0 && !payload_out))
		return -EMSGSIZE;

	r = ring_advance(r, CCCI_HDR_SIZE, ring->capacity);
	if (payload_len > 0) {
		ring_copy_out(ring, r, payload_out, payload_len);
		r = ring_advance(r, payload_len, ring->capacity);
	}

	CCCI_WMB();
	CCCI_WRITE_ONCE(ring->meta->read_idx, r);

	*hdr_out = hdr;
	*payload_len_out = payload_len;
	return 0;
}

int ccci_build_at_frame(struct ccci_header *hdr, uint16_t seq,
			const char *at_cmd, uint32_t *payload_len_out)
{
	size_t len;

	if (!hdr || !at_cmd || !payload_len_out)
		return -EINVAL;

	len = strlen(at_cmd);
	if (len == 0 || len > CCCI_MAX_PAYLOAD_SIZE)
		return -EMSGSIZE;

	memset(hdr, 0, sizeof(*hdr));
	hdr->data[0] = 0;
	hdr->data[1] = CCCI_HDR_SIZE + (uint32_t)len;
	hdr->channel = CCCI_MAKE_CHANNEL(CCCI_UART2_TX, seq);
	hdr->reserved = 0;

	*payload_len_out = (uint32_t)len;
	return 0;
}

const char *ccci_ch_name(uint32_t ch)
{
	switch (CCCI_GET_CHANNEL(ch)) {
	case CCCI_CONTROL_RX: return "CONTROL_RX";
	case CCCI_CONTROL_TX: return "CONTROL_TX";
	case CCCI_SYSTEM_RX:  return "SYSTEM_RX";
	case CCCI_SYSTEM_TX:  return "SYSTEM_TX";
	case CCCI_PCM_RX:     return "PCM_RX";
	case CCCI_PCM_TX:     return "PCM_TX";
	case CCCI_UART1_RX:   return "UART1_META_RX";
	case CCCI_UART1_TX:   return "UART1_META_TX";
	case CCCI_UART2_RX:   return "UART2_AT_RX";
	case CCCI_UART2_TX:   return "UART2_AT_TX";
	case CCCI_FS_RX:      return "FS_NVRAM_RX";
	case CCCI_FS_TX:      return "FS_NVRAM_TX";
	case CCCI_RPC_RX:     return "RPC_RX";
	case CCCI_RPC_TX:     return "RPC_TX";
	case CCCI_MD_LOG_RX:  return "MD_LOG_RX";
	case CCCI_MD_LOG_TX:  return "MD_LOG_TX";
	default:              return "UNKNOWN";
	}
}

#ifdef __KERNEL__

int eccci_build_load_plan(const struct eccci_md_image_info *img,
			  uint64_t mem_base, uint64_t mem_size,
			  struct ccci_load_plan *plan)
{
	uint32_t i;
	uint64_t total = 0;

	if (!img || !plan)
		return -EINVAL;

	memset(plan, 0, sizeof(*plan));
	plan->mem_base = mem_base;
	plan->mem_size = mem_size;

	for (i = 0; i < img->num_sections; i++) {
		const struct eccci_md_section *s = &img->sections[i];
		bool is_boot = false;

		if (strcmp(s->name, "md1rom") == 0) {
			plan->has_md1rom = true;
			is_boot = true;
		} else if (strcmp(s->name, "md1drdi") == 0) {
			plan->has_md1drdi = true;
			is_boot = true;
		} else if (strcmp(s->name, "md1dsp") == 0) {
			plan->has_md1dsp = true;
			is_boot = true;
		} else if (s->is_cert) {
			is_boot = true;
		}

		if (is_boot) {
			plan->boot_section_count++;
			if (total <= U64_MAX - s->size)
				total += s->size;
			else
				total = U64_MAX;
		}
	}

	plan->required_bytes = total;
	plan->fits_in_reserved_mem = (plan->has_md1rom &&
				      plan->has_md1drdi &&
				      plan->has_md1dsp &&
				      total <= mem_size);
	return 0;
}

#endif /* __KERNEL__ */
