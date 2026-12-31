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
