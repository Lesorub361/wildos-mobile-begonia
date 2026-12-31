// SPDX-License-Identifier: GPL-2.0-only
/*
 * MediaTek MT6785 (begonia) Stage-9 MD1 Firmware Loader (gated)
 *
 * Strictly gated by module parameters:
 *   - md_load_fw=1 : streams md1rom/md1drdi/md1dsp/cert* read-only from
 *                    md1img (/dev/sdc19) into mblock-19-md_mem_usage
 *                    (0x00ac000000, 256 MiB) with full bounds checks.
 *   - md_let_go=1  : writes 1 to MD_BOOT_VECTOR_EN (0x20000024) ONLY after
 *                    md_load_fw succeeded, then samples MD1_CFG_BOOT_STATS.
 *
 * Never writes to /dev/sdc19, nvram, nvdata, nvcfg, protect1, or protect2.
 */

#include <linux/delay.h>
#include <linux/errno.h>
#include <linux/fs.h>
#include <linux/io.h>
#include <linux/kernel.h>
#include <linux/seq_file.h>
#include <linux/slab.h>

#include "mt6785_modem_hw.h"
#include "mtk_eccci.h"

#define ECCCI_LOAD_CHUNK_SIZE	(64U * 1024U)

static bool eccci_is_boot_section(const struct eccci_md_section *s)
{
	if (!s)
		return false;
	return strcmp(s->name, "md1rom") == 0 ||
	       strcmp(s->name, "md1drdi") == 0 ||
	       strcmp(s->name, "md1dsp") == 0 ||
	       s->is_cert;
}

int eccci_load_md1_fw(struct eccci_priv *priv, bool do_load)
{
	const struct eccci_mem_region *md_mem = &priv->mem[1]; /* mblock-19 */
	struct file *f;
	void *kbuf;
	void *dst_base;
	uint64_t mem_base, mem_size, write_off = 0;
	uint32_t i, sec_loaded = 0;
	int ret = 0;

	if (!do_load)
		return 0;

	if (priv->img.num_sections == 0) {
		dev_warn(priv->dev, "md_load_fw skipped: no parsed md1img sections\n");
		return -ENOENT;
	}

	mem_base = md_mem->found_in_dt ? md_mem->actual_base : md_mem->expected_base;
	mem_size = md_mem->found_in_dt ? md_mem->actual_size : md_mem->expected_size;

	kbuf = kmalloc(ECCCI_LOAD_CHUNK_SIZE, GFP_KERNEL);
	if (!kbuf)
		return -ENOMEM;

	f = filp_open(priv->md1img_path, O_RDONLY, 0);
	if (IS_ERR(f)) {
		ret = PTR_ERR(f);
		kfree(kbuf);
		return ret;
	}

	dst_base = memremap(mem_base, mem_size, MEMREMAP_WB);
	if (!dst_base)
		dst_base = memremap(mem_base, mem_size, MEMREMAP_WT);
	if (!dst_base)
		dst_base = memremap(mem_base, mem_size, MEMREMAP_WC);
	if (!dst_base) {
		dev_err(priv->dev, "memremap(0x%llx, 0x%llx) failed\n",
			(unsigned long long)mem_base, (unsigned long long)mem_size);
		ret = -ENOMEM;
		goto out_close;
	}

	for (i = 0; i < priv->img.num_sections; i++) {
		const struct eccci_md_section *s = &priv->img.sections[i];
		uint64_t rem, sec_off;

		if (!eccci_is_boot_section(s))
			continue;

		/* Place payload sequentially inside mblock-19 (16-byte aligned) */
		write_off = ALIGN(write_off, 16ULL);
		if (s->size > mem_size || write_off > mem_size - s->size) {
			dev_err(priv->dev, "section %s exceeds mblock-19 bounds\n", s->name);
			ret = -ENOSPC;
			goto out_unmap;
		}

		rem = s->size;
		sec_off = 0;
		while (rem > 0) {
			size_t chunk = (size_t)min_t(uint64_t, rem, ECCCI_LOAD_CHUNK_SIZE);
			loff_t pos = (loff_t)(s->data_offset + sec_off);
			ssize_t nread;

			nread = kernel_read(f, kbuf, chunk, &pos);
			if (nread <= 0) {
				ret = (nread < 0) ? (int)nread : -EIO;
				dev_err(priv->dev, "kernel_read failed for %s at +0x%llx (%d)\n",
					s->name, (unsigned long long)sec_off, ret);
				goto out_unmap;
			}
			memcpy((uint8_t *)dst_base + write_off + sec_off, kbuf, (size_t)nread);
			sec_off += (uint64_t)nread;
			rem -= (uint64_t)nread;
		}

		if (sec_loaded == 0) {
			uint32_t w0 = 0, w1 = 0;

			memcpy(&w0, (uint8_t *)dst_base + write_off, sizeof(w0));
			memcpy(&w1, (uint8_t *)dst_base + write_off + 4, sizeof(w1));

			priv->fw_first_word0 = w0;
			priv->fw_first_word1 = w1;
		}

		write_off += s->size;
		sec_loaded++;
	}

	wmb();
	priv->fw_loaded = (sec_loaded > 0);
	priv->fw_bytes_loaded = write_off;
	priv->fw_sections_loaded = sec_loaded;
	dev_info(priv->dev,
		 "loaded %u MD1 boot sections (%llu bytes) into mblock-19 @ 0x%llx (w0=0x%08x w1=0x%08x)\n",
		 sec_loaded, (unsigned long long)write_off,
		 (unsigned long long)mem_base,
		 priv->fw_first_word0, priv->fw_first_word1);

out_unmap:
	memunmap(dst_base);
out_close:
	filp_close(f, NULL);
	kfree(kbuf);
	return ret;
}

int eccci_md1_let_go(struct eccci_priv *priv, bool do_boot)
{
	void __iomem *bvec;
	void __iomem *md1_stats;
	uint32_t before, after, stats_before = 0, stats_after = 0;

	if (!do_boot)
		return 0;

	if (!priv->fw_loaded) {
		dev_warn(priv->dev, "md_let_go refused: firmware not loaded\n");
		return -EINVAL;
	}

	md1_stats = ioremap(MT6785_MD1_CFG_BASE, 0x1000);
	if (md1_stats) {
		stats_before = readl(md1_stats + 0x00);
		iounmap(md1_stats);
	}

	bvec = ioremap(MT6785_MD_BOOT_VECTOR_EN, 4);
	if (!bvec)
		return -ENOMEM;

	before = readl(bvec);
	wmb();
	writel(1U, bvec);
	wmb();
	after = readl(bvec);
	iounmap(bvec);

	msleep(100);

	md1_stats = ioremap(MT6785_MD1_CFG_BASE, 0x1000);
	if (md1_stats) {
		stats_after = readl(md1_stats + 0x00);
		iounmap(md1_stats);
	}

	priv->md_boot_triggered = true;
	priv->md_boot_stats_before = stats_before;
	priv->md_boot_stats_after = stats_after;
	dev_info(priv->dev,
		 "MD_BOOT_VECTOR_EN: 0x%08x -> 0x%08x, MD1_BOOT_STATS: 0x%08x -> 0x%08x\n",
		 before, after, stats_before, stats_after);
	return 0;
}

int eccci_dump_md_load_ro(struct seq_file *m, struct eccci_priv *priv)
{
	seq_printf(m, "fw_loaded: %s\n", priv->fw_loaded ? "true" : "false");
	seq_printf(m, "fw_sections_loaded: %u\n", priv->fw_sections_loaded);
	seq_printf(m, "fw_bytes_loaded: %llu (0x%llx)\n",
		   (unsigned long long)priv->fw_bytes_loaded,
		   (unsigned long long)priv->fw_bytes_loaded);
	seq_printf(m, "fw_first_words: 0x%08x 0x%08x\n",
		   priv->fw_first_word0, priv->fw_first_word1);
	seq_printf(m, "md_boot_triggered: %s\n", priv->md_boot_triggered ? "true" : "false");
	seq_printf(m, "md_boot_stats_before: 0x%08x\n", priv->md_boot_stats_before);
	seq_printf(m, "md_boot_stats_after: 0x%08x\n", priv->md_boot_stats_after);
	return 0;
}

/*
 * Stage 12: Build real ccci_runtime_feature[39] response in mblock-20
 * (0x8e000000) using the exact live feature_set[] received in HS1, then
 * notify MD1 over AP_CCIF0 H2D_SRAM (channel 15).
 */
#define CCCI_RT_FEATURE_COUNT		39U
#define CCCI_FEATURE_NOT_EXIST		0U
#define CCCI_FEATURE_NOT_SUPPORT	1U
#define CCCI_FEATURE_MUST_SUPPORT	2U

struct ccci_rt_feature_hdr {
	uint8_t  feature_id;
	uint8_t  support_info;
	uint8_t  reserved[2];
	uint32_t data_len;
} __attribute__((packed));

struct ccci_rt_boot_info {
	uint32_t boot_channel;
	uint32_t booting_start_id;
	uint32_t boot_attributes;
	uint32_t boot_ready_id;
} __attribute__((packed));

int eccci_send_hs1_runtime_data(struct eccci_priv *priv)
{
	const struct eccci_mem_region *nc_smem = &priv->mem[2]; /* mblock-20 */
	uint64_t smem_base;
	void *rt_virt;
	uint8_t *p;
	uint32_t i, total_len = 0, busy;
	const uint8_t *md_feat = &priv->sram_rx_buf[0x14];

	if (!priv->ap_ccif_base)
		return -ENODEV;

	smem_base = nc_smem->found_in_dt ? nc_smem->actual_base : nc_smem->expected_base;
	rt_virt = memremap(smem_base, 0x10000, MEMREMAP_WB);
	if (!rt_virt)
		return -ENOMEM;

	memset(rt_virt, 0, 0x1000);
	p = (uint8_t *)rt_virt;

	for (i = 0; i < CCCI_RT_FEATURE_COUNT; i++) {
		struct ccci_rt_feature_hdr hdr;
		uint8_t md_mask = md_feat[i] & 0x0fU;
		uint8_t md_ver  = (md_feat[i] >> 4) & 0x0fU;

		memset(&hdr, 0, sizeof(hdr));
		hdr.feature_id = (uint8_t)i;

		if (i == 0) {
			/* BOOT_INFO (MUST_SUPPORT) */
			struct ccci_rt_boot_info bi;

			memset(&bi, 0, sizeof(bi));
			bi.boot_channel = 0;     /* CCCI_CONTROL_RX */
			bi.booting_start_id = 0; /* NORMAL_BOOT_ID */
			hdr.support_info = (uint8_t)(CCCI_FEATURE_MUST_SUPPORT | (md_ver << 4));
			hdr.data_len = sizeof(bi);
			memcpy(p, &hdr, sizeof(hdr));
			p += sizeof(hdr);
			memcpy(p, &bi, sizeof(bi));
			p += sizeof(bi);
			total_len += (uint32_t)(sizeof(hdr) + sizeof(bi));
		} else {
			uint8_t reply_mask = (md_mask == CCCI_FEATURE_NOT_EXIST) ?
					     CCCI_FEATURE_NOT_EXIST :
					     CCCI_FEATURE_NOT_SUPPORT;
			hdr.support_info = (uint8_t)(reply_mask | (md_ver << 4));
			hdr.data_len = 0;
			memcpy(p, &hdr, sizeof(hdr));
			p += sizeof(hdr);
			total_len += (uint32_t)sizeof(hdr);
		}
	}

	wmb();
	memunmap(rt_virt);

	busy = readl(priv->ap_ccif_base + APCCIF_BUSY);
	if (busy & (1U << MT6785_H2D_SRAM))
		return -EBUSY;

	/* Send CCCI_CONTROL_TX header referencing runtime_data @ mblock-20 */
	writel((uint32_t)smem_base, priv->ap_ccif_base + APCCIF_CHDATA + 0x00);
	writel(total_len,           priv->ap_ccif_base + APCCIF_CHDATA + 0x04);
	writel(0x00000001U,         priv->ap_ccif_base + APCCIF_CHDATA + 0x08); /* CCCI_CONTROL_TX */
	writel(0x5555ffffU,         priv->ap_ccif_base + APCCIF_CHDATA + 0x0c); /* MD_INIT_CHK_ID */
	wmb();
	writel(1U << MT6785_H2D_SRAM, priv->ap_ccif_base + APCCIF_BUSY);
	writel(MT6785_H2D_SRAM,       priv->ap_ccif_base + APCCIF_TCHNUM);

	dev_info(priv->dev,
		 "sent Stage-12 runtime_data (%u features, %u bytes @ 0x%llx) on H2D_SRAM\n",
		 CCCI_RT_FEATURE_COUNT, total_len, (unsigned long long)smem_base);
	return 0;
}
