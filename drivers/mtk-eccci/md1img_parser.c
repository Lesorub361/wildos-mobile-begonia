// SPDX-License-Identifier: GPL-2.0-only
/*
 * Read-only, bounds-checked MTK_IMG_HDR parser for MediaTek md1img.
 *
 * Designed to be compiled both inside the Linux kernel (mtk_eccci.ko)
 * and in userspace (tools/md1img_dump) for CI regression testing.
 */

#ifdef __KERNEL__
#include <linux/kernel.h>
#include <linux/limits.h>
#include <linux/string.h>
#ifndef UINT64_MAX
#define UINT64_MAX U64_MAX
#endif
#include <linux/errno.h>
#include <linux/fs.h>
#include <linux/version.h>
#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 12, 0)
#include <linux/unaligned.h>
#else
#include <asm/unaligned.h>
#endif
#include <linux/device.h>
#include <linux/stat.h>
#else
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#endif

#include "mtk_eccci.h"

static inline uint32_t eccci_get_le32(const uint8_t *p)
{
#ifdef __KERNEL__
	return get_unaligned_le32(p);
#else
	return ((uint32_t)p[0]) |
	       ((uint32_t)p[1] << 8) |
	       ((uint32_t)p[2] << 16) |
	       ((uint32_t)p[3] << 24);
#endif
}

static uint64_t eccci_align_up(uint64_t val, uint64_t align)
{
	uint64_t rem;

	if (align <= 1)
		return val;
	rem = val % align;
	if (!rem)
		return val;
	if (val > UINT64_MAX - (align - rem))
		return UINT64_MAX;
	return val + (align - rem);
}

static bool eccci_is_cert_name(const char *name)
{
	if (!name)
		return false;
	return strncmp(name, "cert1", 5) == 0 || strncmp(name, "cert2", 5) == 0;
}

static bool eccci_is_power_of_two_u32(uint32_t v)
{
	return v != 0 && (v & (v - 1)) == 0;
}

/*
 * Parse a single 512-byte MTK_IMG_HDR starting at @offset within a file
 * of size @file_size. Strictly read-only and overflow-safe.
 *
 * Returns:
 *   0       on success (*next_offset populated)
 *   -ENOENT if header magic does not match (end of image table)
 *   -EINVAL on corrupt/overflowing header fields
 *   -EOVERFLOW if declared payload extends past @file_size
 */
int eccci_parse_single_hdr(const uint8_t *raw, size_t len, uint64_t offset,
			   uint64_t file_size, struct eccci_md_section *out,
			   uint64_t *next_offset)
{
	uint32_t magic, dsize, maddr, ext_magic, hdr_size;
	uint32_t img_type, img_list_end, align_size;
	uint32_t dsize_ext, maddr_ext;
	uint64_t full_dsize, full_maddr, data_off, aligned_dsize, next;
	size_t i;

	if (!raw || !out || !next_offset || len < MTK_IMG_HDR_SIZE)
		return -EINVAL;

	magic = eccci_get_le32(raw + 0);
	if (magic != MTK_IMG_HDR_MAGIC)
		return -ENOENT;

	dsize        = eccci_get_le32(raw + 4);
	maddr        = eccci_get_le32(raw + 40);
	ext_magic    = eccci_get_le32(raw + 48);
	hdr_size     = eccci_get_le32(raw + 52);
	img_type     = eccci_get_le32(raw + 60);
	img_list_end = eccci_get_le32(raw + 64);
	align_size   = eccci_get_le32(raw + 68);
	dsize_ext    = eccci_get_le32(raw + 72);
	maddr_ext    = eccci_get_le32(raw + 76);

	if (ext_magic == MTK_IMG_HDR_EXT_MAGIC) {
		if (hdr_size == 0)
			hdr_size = MTK_IMG_HDR_SIZE;
		if (hdr_size < MTK_IMG_HDR_SIZE || hdr_size > 4096U)
			return -EINVAL;
		if (align_size == 0)
			align_size = MTK_IMG_DEFAULT_ALIGN;
		if (!eccci_is_power_of_two_u32(align_size) || align_size > 4096U)
			return -EINVAL;
		full_dsize = ((uint64_t)dsize_ext << 32) | dsize;
		full_maddr = ((uint64_t)maddr_ext << 32) | maddr;
	} else {
		hdr_size = MTK_IMG_HDR_SIZE;
		align_size = MTK_IMG_DEFAULT_ALIGN;
		full_dsize = dsize;
		full_maddr = maddr;
	}

	/* Guard against absurd sizes and arithmetic overflow */
	if (full_dsize > ECCCI_MAX_MD1IMG_BYTES)
		return -EINVAL;
	if (offset > UINT64_MAX - hdr_size)
		return -EINVAL;

	data_off = offset + hdr_size;
	if (file_size > 0) {
		if (data_off > file_size || full_dsize > file_size - data_off)
			return -EOVERFLOW;
	}

	aligned_dsize = eccci_align_up(full_dsize, align_size);
	if (aligned_dsize == UINT64_MAX || data_off > UINT64_MAX - aligned_dsize)
		return -EINVAL;

	next = data_off + aligned_dsize;
	if (next <= offset)
		return -EINVAL;

	memset(out, 0, sizeof(*out));
	out->offset      = offset;
	out->data_offset = data_off;
	out->size        = full_dsize;
	out->maddr       = full_maddr;
	out->img_type    = img_type;
	out->ext_magic   = ext_magic;
	out->align_size  = align_size;
	out->is_last     = (img_list_end != 0);

	for (i = 0; i < MTK_IMG_HDR_NAME_LEN; i++) {
		char c = (char)raw[8 + i];

		if (c == '\0')
			break;
		if (c >= 0x20 && c <= 0x7e)
			out->name[i] = c;
		else
			out->name[i] = '?';
	}
	out->name[MTK_IMG_HDR_NAME_LEN] = '\0';
	out->is_cert = eccci_is_cert_name(out->name);

	*next_offset = next;
	return 0;
}

#ifdef __KERNEL__

static bool eccci_is_forbidden_path(const char *path)
{
	/*
	 * Extra defensive belt-and-suspenders check: never even open
	 * known IMEI/calibration partitions in Stage 1.
	 */
	if (!path)
		return true;
	if (strstr(path, "nvram") || strstr(path, "nvdata") ||
	    strstr(path, "nvcfg") || strstr(path, "protect1") ||
	    strstr(path, "protect2"))
		return true;
	return false;
}

int eccci_parse_md1img_file(const char *path, struct eccci_md_image_info *info,
			    struct device *dev)
{
	struct file *f;
	uint8_t hdr[MTK_IMG_HDR_SIZE];
	loff_t file_size, pos;
	uint64_t next_pos;
	int ret = 0;

	if (!path || !info)
		return -EINVAL;

	memset(info, 0, sizeof(*info));

	if (eccci_is_forbidden_path(path)) {
		if (dev)
			dev_err(dev, "refusing to touch protected partition path: %s\n", path);
		return -EACCES;
	}

	f = filp_open(path, O_RDONLY, 0);
	if (IS_ERR(f)) {
		ret = PTR_ERR(f);
		if (dev)
			dev_info(dev, "md1img not readable at '%s' (%d)\n", path, ret);
		return ret;
	}

	file_size = i_size_read(file_inode(f));
	if (file_size < 0) {
		ret = -EINVAL;
		goto out_close;
	}
	if (file_size == 0) {
		/* Block devices may report 0 on i_size_read(); cap safely. */
		info->total_size = 0;
	} else {
		info->total_size = (uint64_t)file_size;
	}

	pos = 0;
	while (info->num_sections < ECCCI_MAX_SECTIONS) {
		struct eccci_md_section *sec = &info->sections[info->num_sections];
		ssize_t nread;

		if (info->total_size > 0 &&
		    (uint64_t)pos + MTK_IMG_HDR_SIZE > info->total_size)
			break;
		if ((uint64_t)pos >= ECCCI_MAX_MD1IMG_BYTES) {
			info->truncated = true;
			break;
		}

		nread = kernel_read(f, hdr, sizeof(hdr), &pos);
		if (nread < 0) {
			ret = (int)nread;
			break;
		}
		if (nread < (ssize_t)sizeof(hdr))
			break;

		/* kernel_read() advanced pos by MTK_IMG_HDR_SIZE; pass section start */
		ret = eccci_parse_single_hdr(hdr, sizeof(hdr),
					     (uint64_t)pos - MTK_IMG_HDR_SIZE,
					     info->total_size, sec, &next_pos);
		if (ret == -ENOENT) {
			/* Clean end of MTK_IMG_HDR chain */
			ret = 0;
			break;
		}
		if (ret < 0) {
			if (dev)
				dev_warn(dev, "md1img header parse stopped at 0x%llx (%d)\n",
					 (unsigned long long)(pos - MTK_IMG_HDR_SIZE), ret);
			info->truncated = true;
			/* Keep sections parsed so far if at least one succeeded */
			if (info->num_sections > 0)
				ret = 0;
			break;
		}

		info->num_sections++;
		if (sec->is_last)
			break;

		pos = (loff_t)next_pos;
	}

out_close:
	filp_close(f, NULL);
	return ret;
}

#endif /* __KERNEL__ */
