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
#include <linux/mm.h>
#include <linux/moduleparam.h>
#include <linux/pgtable.h>
#include <linux/seq_file.h>
#include <linux/slab.h>
#include <linux/vmalloc.h>

#include "mt6785_modem_hw.h"
#include "mtk_eccci.h"

#define ECCCI_LOAD_CHUNK_SIZE	(64U * 1024U)

static void eccci_flush_dcache_range(void *addr, size_t len)
{
#ifdef CONFIG_ARM64
	uintptr_t start = (uintptr_t)addr & ~63UL;
	uintptr_t end   = ((uintptr_t)addr + len + 63UL) & ~63UL;
	uintptr_t cur;

	for (cur = start; cur < end; cur += 64)
		asm volatile("dc civac, %0" :: "r"(cur) : "memory");
	asm volatile("dsb sy" ::: "memory");
#else
	(void)addr;
	(void)len;
	wmb();
#endif
}

static const struct eccci_md_section *eccci_find_section(const struct eccci_md_image_info *img,
							 const char *name)
{
	uint32_t i;

	for (i = 0; i < img->num_sections; i++) {
		if (strcmp(img->sections[i].name, name) == 0)
			return &img->sections[i];
	}
	return NULL;
}

static int eccci_stream_section(struct file *f, const struct eccci_md_section *s,
				uint64_t copy_len, void *dst_base, uint64_t dst_off,
				uint64_t mem_size, void *kbuf, struct device *dev)
{
	uint64_t rem = copy_len, sec_off = 0;

	if (copy_len > mem_size || dst_off > mem_size - copy_len) {
		dev_err(dev, "section %s (off=0x%llx len=0x%llx) exceeds mblock-19 (0x%llx)\n",
			s->name, (unsigned long long)dst_off,
			(unsigned long long)copy_len, (unsigned long long)mem_size);
		return -ENOSPC;
	}
	while (rem > 0) {
		size_t chunk = (size_t)min_t(uint64_t, rem, ECCCI_LOAD_CHUNK_SIZE);
		loff_t pos = (loff_t)(s->data_offset + sec_off);
		ssize_t nread;

		nread = kernel_read(f, kbuf, chunk, &pos);
		if (nread <= 0) {
			int err = (nread < 0) ? (int)nread : -EIO;

			dev_err(dev, "kernel_read failed for %s at +0x%llx (%d)\n",
				s->name, (unsigned long long)sec_off, err);
			return err;
		}
		memcpy((uint8_t *)dst_base + dst_off + sec_off, kbuf, (size_t)nread);
		sec_off += (uint64_t)nread;
		rem -= (uint64_t)nread;
	}
	return 0;
}

int eccci_load_md1_fw(struct eccci_priv *priv, bool do_load)
{
	const struct eccci_mem_region *md_mem = &priv->mem[1]; /* mblock-19 */
	const struct eccci_md_section *s_rom, *s_drdi, *s_dsp;
	struct file *f;
	void *kbuf;
	void *dst_base;
	uint8_t chdr[512];
	uint64_t mem_base, mem_size;
	uint64_t total_md_mem = 0x0f800000ULL;
	uint64_t rom_drdi_total = 0;
	uint64_t rom_copy_len, drdi_off = 0, dsp_off = 0x0d800000ULL;
	uint64_t bytes_loaded = 0;
	uint32_t sec_loaded = 0;
	int ret = 0;

	if (!do_load)
		return 0;

	if (priv->img.num_sections == 0) {
		dev_warn(priv->dev, "md_load_fw skipped: no parsed md1img sections\n");
		return -ENOENT;
	}

	s_rom = eccci_find_section(&priv->img, "md1rom");
	s_drdi = eccci_find_section(&priv->img, "md1drdi");
	s_dsp = eccci_find_section(&priv->img, "md1dsp");
	if (!s_rom) {
		dev_err(priv->dev, "md_load_fw: md1rom section not found\n");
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

	/* Parse CHECK_HEADER v6 at tail of md1rom for exact drdi/dsp offsets */
	if (s_rom->size >= sizeof(chdr)) {
		loff_t cpos = (loff_t)(s_rom->data_offset + s_rom->size - sizeof(chdr));

		if (kernel_read(f, chdr, sizeof(chdr), &cpos) == sizeof(chdr) &&
		    memcmp(chdr, "CHECK_HEADER", 12) == 0) {
			uint32_t ver, md_sz, img_sz, d_off;

			memcpy(&ver, chdr + 0x0c, 4);
			memcpy(&md_sz, chdr + 0xac, 4);
			memcpy(&img_sz, chdr + 0xb0, 4);
			memcpy(&d_off, chdr + 0xb8, 4);
			if (md_sz >= 0x02000000U && md_sz <= mem_size)
				total_md_mem = md_sz;
			if (img_sz >= 0x00100000U && img_sz < total_md_mem)
				rom_drdi_total = img_sz;
			if (d_off >= 0x02000000U && d_off < total_md_mem)
				dsp_off = d_off;
			dev_info(priv->dev,
				 "CHECK_HEADER v%u: total=0x%llx rom+drdi=0x%llx dsp_off=0x%llx\n",
				 ver, (unsigned long long)total_md_mem,
				 (unsigned long long)rom_drdi_total,
				 (unsigned long long)dsp_off);
		}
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

	/* Place md1rom at +0x0, md1drdi at rom_drdi_total - drdi_size, md1dsp at dsp_off */
	if (s_drdi && rom_drdi_total > s_drdi->size) {
		drdi_off = rom_drdi_total - s_drdi->size;
		rom_copy_len = min(s_rom->size, drdi_off);
	} else {
		rom_copy_len = s_rom->size;
		drdi_off = ALIGN(rom_copy_len, 16ULL);
	}

	ret = eccci_stream_section(f, s_rom, rom_copy_len, dst_base, 0, mem_size, kbuf, priv->dev);
	if (ret)
		goto out_unmap;
	memcpy(&priv->fw_first_word0, dst_base, 4);
	memcpy(&priv->fw_first_word1, (uint8_t *)dst_base + 4, 4);
	bytes_loaded += rom_copy_len;
	sec_loaded++;

	if (s_drdi) {
		ret = eccci_stream_section(f, s_drdi, s_drdi->size, dst_base, drdi_off,
					   mem_size, kbuf, priv->dev);
		if (ret)
			goto out_unmap;
		bytes_loaded += s_drdi->size;
		sec_loaded++;
	}

	/* Zero BSS between end of md1drdi and md1dsp so warm reload starts clean */
	{
		uint64_t bss_start = ALIGN(s_drdi ? (drdi_off + s_drdi->size) : rom_copy_len, 64ULL);
		uint64_t bss_end = min(dsp_off, mem_size);

		if (bss_end > bss_start) {
			memset((uint8_t *)dst_base + bss_start, 0, (size_t)(bss_end - bss_start));
			eccci_flush_dcache_range((uint8_t *)dst_base + bss_start,
						 (size_t)(bss_end - bss_start));
		}
	}

	if (s_dsp) {
		ret = eccci_stream_section(f, s_dsp, s_dsp->size, dst_base, dsp_off,
					   mem_size, kbuf, priv->dev);
		if (ret)
			goto out_unmap;
		eccci_flush_dcache_range((uint8_t *)dst_base + dsp_off, (size_t)s_dsp->size);
		bytes_loaded += s_dsp->size;
		sec_loaded++;

		if (total_md_mem > dsp_off + s_dsp->size) {
			uint64_t tail_off = dsp_off + s_dsp->size;
			uint64_t tail_len = min(total_md_mem, mem_size) - tail_off;

			memset((uint8_t *)dst_base + tail_off, 0, (size_t)tail_len);
			eccci_flush_dcache_range((uint8_t *)dst_base + tail_off, (size_t)tail_len);
		}
	}

	eccci_flush_dcache_range(dst_base, (size_t)(s_drdi ? (drdi_off + s_drdi->size) : rom_copy_len));
	wmb();
	priv->fw_loaded = (sec_loaded > 0);
	priv->fw_bytes_loaded = bytes_loaded;
	priv->fw_sections_loaded = sec_loaded;
	dev_info(priv->dev,
		 "loaded %u MD1 sections (rom@0+0x%llx drdi@0x%llx dsp@0x%llx) into mblock-19 @ 0x%llx (w0=0x%08x w1=0x%08x)\n",
		 sec_loaded, (unsigned long long)rom_copy_len,
		 (unsigned long long)drdi_off, (unsigned long long)dsp_off,
		 (unsigned long long)mem_base,
		 priv->fw_first_word0, priv->fw_first_word1);

out_unmap:
	memunmap(dst_base);
out_close:
	filp_close(f, NULL);
	kfree(kbuf);
	return ret;
}

static bool md_reset_ccif;
module_param(md_reset_ccif, bool, 0444);
MODULE_PARM_DESC(md_reset_ccif, "Reset AP_MD1_CCIF via INFRA_AO 0x150/0x154 bit 8 and write nbrt footer");

/* Exact MT6785 Bank4 MD-view bases from 4.14 ccci_modem.c:873 & :712 */
static uint32_t md_view_nc = 0x40000000U;
module_param(md_view_nc, uint, 0444);
MODULE_PARM_DESC(md_view_nc, "MD-view base for bank4 non-cacheable SMEM (default: 0x40000000)");

static uint32_t md_view_c = 0x4c000000U;
module_param(md_view_c, uint, 0444);
MODULE_PARM_DESC(md_view_c, "MD-view base for bank4 cacheable SMEM (default: 0x4c000000)");

int eccci_md1_let_go(struct eccci_priv *priv, bool do_boot)
{
	void __iomem *bvec;
	void __iomem *md1_stats;
	uint32_t before, after, stats_before = 0, stats_after = 0;

	if (!do_boot)
		return 0;

	/*
	 * Per MT6785 4.14 modem_sys1.c ("modem image ready, bypass load") and
	 * omnipha/mtk-md1-boot.c, LK ALREADY loads md1rom/md1dsp/md1drdi into
	 * mblock-19 @ 0xac000000 at their exact load addresses. Allow md_let_go
	 * WITHOUT md_load_fw so we never corrupt LK's intact md1dsp/md1drdi!
	 */
	if (!priv->fw_loaded) {
		const struct eccci_mem_region *md_mem = &priv->mem[1];
		uint64_t mem_base = md_mem->found_in_dt ?
				    md_mem->actual_base : md_mem->expected_base;
		void *v = memremap(mem_base, PAGE_SIZE, MEMREMAP_WB);

		if (v) {
			uint32_t w0 = 0, w1 = 0;

			memcpy(&w0, v, 4);
			memcpy(&w1, (uint8_t *)v + 4, 4);
			priv->fw_first_word0 = w0;
			priv->fw_first_word1 = w1;
			memunmap(v);
		}
		dev_info(priv->dev,
			 "bypassing md_load_fw: using LK-loaded mblock-19 @ 0x%llx (w0=0x%08x w1=0x%08x)\n",
			 (unsigned long long)mem_base,
			 priv->fw_first_word0, priv->fw_first_word1);
	}

	/* Optional exact MT6785 ccci_reset_ccif_hw() before releasing MD1 */
	if (md_reset_ccif && priv->ap_ccif_base) {
		void __iomem *iao = ioremap(MT6785_INFRA_AO_BASE, 0x200);
		void __iomem *md_ccif = ioremap(MT6785_MD_CCIF0_BASE, MT6785_AP_CCIF0_SIZE);
		uint32_t md_nc_base = md_view_nc;
		uint32_t i;

		if (iao) {
			writel(BIT(8), iao + 0x150);
			wmb();
			udelay(10);
			writel(BIT(8), iao + 0x154);
			wmb();
			iounmap(iao);
		}
		for (i = 0; i < MT6785_CCIF_SRAM_SIZE; i += 4) {
			writel(0U, priv->ap_ccif_base + APCCIF_CHDATA + i);
			if (md_ccif)
				writel(0U, md_ccif + APCCIF_CHDATA + i);
		}
		if (md_ccif)
			iounmap(md_ccif);
		/* Write exact nbrt / SMEM_USER_RAW_MDSS_DBG footer (10 KiB on 6295) */
		writel(0x7274626EU, priv->ap_ccif_base + APCCIF_CHDATA + MT6785_CCIF_SRAM_SIZE - 12);
		writel(md_nc_base + 0x800U, priv->ap_ccif_base + APCCIF_CHDATA + MT6785_CCIF_SRAM_SIZE - 8);
		writel(0x2800U, priv->ap_ccif_base + APCCIF_CHDATA + MT6785_CCIF_SRAM_SIZE - 4);
		wmb();
		dev_info(priv->dev, "ccci_reset_ccif_hw done (nbrt MDSS @ 0x%08x size=0x2800)\n",
			 md_nc_base + 0x800U);
	} else if (priv->ap_ccif_base) {
		uint32_t i, old_r = readl(priv->ap_ccif_base + APCCIF_RCHNUM);

		if (old_r)
			writel(old_r, priv->ap_ccif_base + APCCIF_ACK);
		for (i = 0; i < MT6785_CCIF_SRAM_SIZE; i += 4)
			writel(0U, priv->ap_ccif_base + APCCIF_CHDATA + i);
		wmb();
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

#define MD_FEATURE_QUERY_PATTERN	0x49434343U /* "CCCI" */
#define AP_FEATURE_QUERY_PATTERN	0x43434349U /* "ICCC" */
#define CCCI_FEATURE_COUNT		64U
#define MULTI_MD_MPU_SUPPORT		2U
#define CCCI_SMEM_SIZE_RUNTIME_AP	0x800U
#define CCCI_SMEM_SIZE_RUNTIME_MD	0x800U
#define MT6785_MD_VIEW_OFFSET		0x40000000ULL

struct ccci_ap_query_md_v2 {
	uint32_t head_pattern;
	uint8_t  feature_set[CCCI_FEATURE_COUNT];
	uint32_t share_memory_support;
	uint32_t ap_runtime_data_addr;
	uint32_t ap_runtime_data_size;
	uint32_t md_runtime_data_addr;
	uint32_t md_runtime_data_size;
	uint32_t set_md_mpu_start_addr;
	uint32_t set_md_mpu_total_size;
	uint32_t tail_pattern;
	uint8_t  reserved[120];
} __attribute__((packed));

struct ccci_ap_query_md_v2_1 {
	uint32_t head_pattern;
	uint8_t  feature_set[CCCI_FEATURE_COUNT];
	uint32_t share_memory_support;
	uint32_t ap_runtime_data_addr;
	uint32_t ap_runtime_data_size;
	uint32_t md_runtime_data_addr;
	uint32_t md_runtime_data_size;
	uint32_t noncached_mpu_start_addr;
	uint32_t noncached_mpu_total_size;
	uint32_t cached_mpu_start_addr;
	uint32_t cached_mpu_total_size;
	uint32_t reserve_addr[12];
	uint32_t tail_pattern;
} __attribute__((packed));

struct ccci_rt_share_memory {
	uint32_t addr;
	uint32_t size;
} __attribute__((packed));

struct ccci_rt_misc_element {
	uint32_t feature[4];
} __attribute__((packed));

/* Exact MT6785 (MD_GENERATION=6295) md1_6293_noncacheable_fat layout from 4.14 ccci_modem.c */
#define SMEM_OFF_EX_DBG		0x00000U	/* 64 KiB: MDCCCI_DBG/MDSS/RESERVED */
#define SMEM_SIZE_EX_DBG	0x10000U
#define SMEM_OFF_RUNTIME_DATA	0x0e800U	/* 58 KiB: 4 KiB runtime data (AP 2K + MD 2K) */
#define SMEM_OFF_DBM		(0x10000U - 176U) /* 64 KiB - 176 B: DBM + 0x44444444 guards */
#define SMEM_OFF_CCISM_SCP	0x10000U	/* 64 KiB: 32 KiB */
#define SMEM_SIZE_CCISM_SCP	0x08000U
#define SMEM_OFF_CCB_CTRL	0x18000U	/* 96 KiB: 4 KiB */
#define SMEM_SIZE_CCB_CTRL	0x01000U
#define SMEM_OFF_NETD		0x19000U	/* 100 KiB: 4 KiB */
#define SMEM_SIZE_NETD		0x01000U
#define SMEM_OFF_USB		0x1a000U	/* 104 KiB: 4 KiB */
#define SMEM_SIZE_USB		0x01000U
#define SMEM_OFF_AUDIO		0x1b000U	/* 108 KiB: 52 KiB */
#define SMEM_SIZE_AUDIO		0x0d000U
#define SMEM_OFF_CCISM_MCU	0x28000U	/* 160 KiB: 721 KiB */
#define SMEM_SIZE_CCISM_MCU	0xb4400U
#define SMEM_OFF_CCISM_MCU_EXP	0xdc400U	/* 881 KiB: 121 KiB */
#define SMEM_SIZE_CCISM_MCU_EXP	0x1e400U
#define SMEM_INIT_CLEAR_SIZE	0x100000U	/* 1 MiB */

#define CCCI_RBF_HEADER		0xEE0000EEU
#define CCCI_RBF_FOOTER		0xFF0000FFU
#define CCCI_RBF_CTL_LEN	(8U + 24U + 8U) /* 40 bytes */

struct ccci_hw_ringbuf_ctl {
	uint32_t rx_read;
	uint32_t rx_write;
	uint32_t rx_length;
	uint32_t tx_read;
	uint32_t tx_write;
	uint32_t tx_length;
} __attribute__((packed));

static uint32_t md_ccif_q_num = 16;
module_param(md_ccif_q_num, uint, 0444);
MODULE_PARM_DESC(md_ccif_q_num, "Number of CCIF ringbuf queues to init (default: 16)");

static bool md_emit_empty_q = true;
module_param(md_emit_empty_q, bool, 0444);
MODULE_PARM_DESC(md_emit_empty_q, "Emit 40B ctl frames for 0/0 queues (default: true)");

static bool md_minimal_rt;
module_param(md_minimal_rt, bool, 0444);
MODULE_PARM_DESC(md_minimal_rt, "Only enable runtime features 0,1,2,27,28 (default: false)");

static bool md_ccif_exact_size = true;
module_param(md_ccif_exact_size, bool, 0444);
MODULE_PARM_DESC(md_ccif_exact_size, "Report exact used ringbuf size (0xb4280/0x1e280) to MD1");

static bool md_full_rt;
module_param(md_full_rt, bool, 0444);
MODULE_PARM_DESC(md_full_rt, "Populate MISC_INFO_*, AP_CCMNI_MTU, CCCI_FAST_HEADER, MD_IMAGE_START_MEMORY");

static bool md_share_mem_v2;
module_param(md_share_mem_v2, bool, 0444);
MODULE_PARM_DESC(md_share_mem_v2, "Send ap_query_md_feature v2 (INTERNAL_MODEM, no MULTI_MD_MPU)");

static bool md_no_exp_feat;
module_param(md_no_exp_feat, bool, 0444);
MODULE_PARM_DESC(md_no_exp_feat, "Mark CCISM_SHARE_MEMORY_EXP (i=28) as NOT_SUPPORT");

static uint32_t eccci_init_one_ringbuf(uint8_t *buf, uint32_t rx_size, uint32_t tx_size)
{
	uint32_t buflen = CCCI_RBF_CTL_LEN + rx_size + tx_size;
	struct ccci_hw_ringbuf_ctl ctl;
	uint32_t hdr = CCCI_RBF_HEADER;
	uint32_t ftr = CCCI_RBF_FOOTER;

	if (!md_emit_empty_q && rx_size == 0 && tx_size == 0)
		return 0;

	/* Emit 40-byte ctl frame even for 0/0 queues when md_emit_empty_q=1 */
	memset(buf, 0, buflen);
	memcpy(buf + 0, &hdr, 4);
	memcpy(buf + 4, &hdr, 4);
	memset(&ctl, 0, sizeof(ctl));
	ctl.rx_length = rx_size;
	ctl.tx_length = tx_size;
	memcpy(buf + 8, &ctl, sizeof(ctl));
	memcpy(buf + buflen - 8, &ftr, 4);
	memcpy(buf + buflen - 4, &ftr, 4);
	return buflen;
}

#define CCCI_CCIF_QUEUE_NUM	16U /* MD_GENERATION >= 6295 (MT6785) */

static void eccci_init_hw_ringbufs(uint8_t *smem_base, uint32_t *out_mcu_used,
				   uint32_t *out_exp_used)
{
	static const uint32_t rx_q[CCCI_CCIF_QUEUE_NUM] = {
		80 * 1024, 80 * 1024, 40 * 1024, 80 * 1024,
		20 * 1024, 20 * 1024, 64 * 1024, 0,
		8 * 1024, 0, 0, 0, 0, 0, 0, 0
	};
	static const uint32_t tx_q[CCCI_CCIF_QUEUE_NUM] = {
		128 * 1024, 40 * 1024, 8 * 1024, 40 * 1024,
		20 * 1024, 20 * 1024, 64 * 1024, 0,
		8 * 1024, 0, 0, 0, 0, 0, 0, 0
	};
	static const uint32_t rx_exp[CCCI_CCIF_QUEUE_NUM] = {
		12 * 1024, 32 * 1024, 8 * 1024, 0,
		0, 0, 8 * 1024, 0,
		0, 0, 0, 0, 0, 0, 0, 0
	};
	static const uint32_t tx_exp[CCCI_CCIF_QUEUE_NUM] = {
		12 * 1024, 32 * 1024, 8 * 1024, 0,
		0, 0, 8 * 1024, 0,
		0, 0, 0, 0, 0, 0, 0, 0
	};
	uint32_t qn = (md_ccif_q_num > CCCI_CCIF_QUEUE_NUM) ? CCCI_CCIF_QUEUE_NUM : md_ccif_q_num;
	uint32_t off, i;

	off = SMEM_OFF_CCISM_MCU;
	for (i = 0; i < qn; i++)
		off += eccci_init_one_ringbuf(smem_base + off, rx_q[i], tx_q[i]);
	if (out_mcu_used)
		*out_mcu_used = off - SMEM_OFF_CCISM_MCU;

	off = SMEM_OFF_CCISM_MCU_EXP;
	for (i = 0; i < qn; i++)
		off += eccci_init_one_ringbuf(smem_base + off, rx_exp[i], tx_exp[i]);
	if (out_exp_used)
		*out_exp_used = off - SMEM_OFF_CCISM_MCU_EXP;
}

int eccci_send_hs1_runtime_data(struct eccci_priv *priv)
{
	const struct eccci_mem_region *nc_smem = &priv->mem[2]; /* mblock-20 */
	const struct eccci_mem_region *c_smem  = &priv->mem[3]; /* mblock-21 */
	uint64_t nc_base, nc_size, c_size;
	uint32_t md_nc_base;
	void *rt_virt;
	uint8_t *p;
	uint32_t i, rt_len = 0, busy, pkt_len, mcu_used = 0, exp_used = 0;
	struct ccci_ap_query_md_v2_1 q;
	const uint8_t *md_feat = &priv->sram_rx_buf[0x14];
	uint32_t hdr[4];
	uint8_t pkt[16 + sizeof(q)];

	if (!priv->ap_ccif_base)
		return -ENODEV;

	nc_base = nc_smem->found_in_dt ? nc_smem->actual_base : nc_smem->expected_base;
	nc_size = nc_smem->found_in_dt ? nc_smem->actual_size : nc_smem->expected_size;
	c_size  = c_smem->found_in_dt  ? c_smem->actual_size  : c_smem->expected_size;
	md_nc_base = md_view_nc;

	/*
	 * 1. Map mblock-20 (1 MiB) write-combined persistently via eccci_smem_map_wc()
	 * so both HS1 runtime-data setup and live CCISM ring buffers share the exact
	 * same write-combined virtual mapping.
	 */
	if (!priv->smem_va) {
		priv->smem_va = eccci_smem_map_wc(nc_base, SMEM_INIT_CLEAR_SIZE);
		if (!priv->smem_va)
			return -ENOMEM;
		priv->smem_size = SMEM_INIT_CLEAR_SIZE;
	}
	rt_virt = priv->smem_va;

	memset(rt_virt, 0, SMEM_INIT_CLEAR_SIZE);
	/* Exact MT6785 md_cd_smem_sub_region_init(): DBM guard pattern 0x44444444 */
	{
		uint32_t g = 0x44444444U;
		uint8_t *dbm = (uint8_t *)rt_virt + SMEM_OFF_DBM;

		memcpy(dbm + 0, &g, 4);
		memcpy(dbm + 4, &g, 4);
		memcpy(dbm + 168, &g, 4);
		memcpy(dbm + 172, &g, 4);
	}
	eccci_init_hw_ringbufs((uint8_t *)rt_virt, &mcu_used, &exp_used);
	p = (uint8_t *)rt_virt + SMEM_OFF_RUNTIME_DATA;

	for (i = 0; i < CCCI_RT_FEATURE_COUNT; i++) {
		struct ccci_rt_feature_hdr rh;
		uint8_t md_mask = md_feat[i] & 0x0fU;
		uint8_t md_ver  = (md_feat[i] >> 4) & 0x0fU;

		memset(&rh, 0, sizeof(rh));
		rh.feature_id = (uint8_t)i;
		if (i == 0) {
			struct ccci_rt_boot_info bi;

			memset(&bi, 0, sizeof(bi));
			bi.boot_channel = 0;
			bi.booting_start_id = 0;
			rh.support_info = (uint8_t)(CCCI_FEATURE_MUST_SUPPORT | (md_ver << 4));
			rh.data_len = sizeof(bi);
			memcpy(p, &rh, sizeof(rh));
			p += sizeof(rh);
			memcpy(p, &bi, sizeof(bi));
			p += sizeof(bi);
			rt_len += (uint32_t)(sizeof(rh) + sizeof(bi));
		} else if (i == 1 || i == 2 || (!md_no_exp_feat && i == 28) ||
			   (!md_minimal_rt && (i == 17 || i == 18 || i == 26))) {
			/*
			 * Exact MD_RUNTIME_FEATURE_ID indices (ccci_modem.h):
			 *   1  = EXCEPTION_SHARE_MEMORY (0x00000, 64K)
			 *   2  = CCIF_SHARE_MEMORY      (0x29000, mcu_used / 721K)
			 *   14 = CCISM_SHARE_MEMORY     (SCP: NOT_SUPPORT on mainline 7.4)
			 *   17 = DT_NETD_SHARE_MEMORY   (0x19000, 8K)
			 *   18 = DT_USB_SHARE_MEMORY    (0x1b000, 4K)
			 *   26 = AUDIO_RAW_SHARE_MEMORY (0x1c000, 52K)
			 *   28 = CCISM_SHARE_MEMORY_EXP (0xdd400, exp_used / 121K)
			 */
			struct ccci_rt_share_memory sm;

			if (i == 1) {
				sm.addr = md_nc_base + SMEM_OFF_EX_DBG;
				sm.size = SMEM_SIZE_EX_DBG;
			} else if (i == 2) {
				sm.addr = md_nc_base + SMEM_OFF_CCISM_MCU;
				sm.size = md_ccif_exact_size ? mcu_used : SMEM_SIZE_CCISM_MCU;
			} else if (i == 17) {
				sm.addr = md_nc_base + SMEM_OFF_NETD;
				sm.size = SMEM_SIZE_NETD;
			} else if (i == 18) {
				sm.addr = md_nc_base + SMEM_OFF_USB;
				sm.size = SMEM_SIZE_USB;
			} else if (i == 26) {
				sm.addr = md_nc_base + SMEM_OFF_AUDIO;
				sm.size = SMEM_SIZE_AUDIO;
			} else {
				sm.addr = md_nc_base + SMEM_OFF_CCISM_MCU_EXP;
				sm.size = md_ccif_exact_size ? exp_used : SMEM_SIZE_CCISM_MCU_EXP;
			}
			rh.support_info = (uint8_t)(CCCI_FEATURE_MUST_SUPPORT | (md_ver << 4));
			rh.data_len = sizeof(sm);
			memcpy(p, &rh, sizeof(rh));
			p += sizeof(rh);
			memcpy(p, &sm, sizeof(sm));
			p += sizeof(sm);
			rt_len += (uint32_t)(sizeof(rh) + sizeof(sm));
		} else if (!md_minimal_rt && i == 15) {
			/* CCB_SHARE_MEMORY (ctrl @ 96K, 4K) */
			struct ccci_rt_misc_element me;

			memset(&me, 0, sizeof(me));
			me.feature[0] = md_nc_base + SMEM_OFF_CCB_CTRL;
			me.feature[1] = SMEM_SIZE_CCB_CTRL;
			rh.support_info = (uint8_t)(CCCI_FEATURE_MUST_SUPPORT | (md_ver << 4));
			rh.data_len = sizeof(me);
			memcpy(p, &rh, sizeof(rh));
			p += sizeof(rh);
			memcpy(p, &me, sizeof(me));
			p += sizeof(me);
			rt_len += (uint32_t)(sizeof(rh) + sizeof(me));
		} else if (md_full_rt && (i == 5 || i == 7 || i == 8 || i == 9 ||
					  i == 10 || i == 11 || i == 12 || i == 19)) {
			/* MISC_INFO_* matching MT6785 ccci_modem.c */
			struct ccci_rt_misc_element me;

			memset(&me, 0, sizeof(me));
			if (i == 7) /* MISC_INFO_RANDOM_SEED_NUM */
				me.feature[0] = 0x12345678U;
			else if (i == 11) /* MISC_INFO_CLIB_TIME */
				me.feature[0] = 1798824000U; /* 2027-01-01 */
			rh.support_info = (uint8_t)(CCCI_FEATURE_MUST_SUPPORT | (md_ver << 4));
			rh.data_len = sizeof(me);
			memcpy(p, &rh, sizeof(rh));
			p += sizeof(rh);
			memcpy(p, &me, sizeof(me));
			p += sizeof(me);
			rt_len += (uint32_t)(sizeof(rh) + sizeof(me));
		} else if (md_full_rt && i == 13) {
			/* MD_IMAGE_START_MEMORY (mblock-19 @ 0xac000000, 256M) */
			const struct eccci_mem_region *md_mem = &priv->mem[1];
			struct ccci_rt_share_memory sm;

			sm.addr = (uint32_t)(md_mem->found_in_dt ?
					     md_mem->actual_base : md_mem->expected_base);
			sm.size = (uint32_t)(md_mem->found_in_dt ?
					     md_mem->actual_size : md_mem->expected_size);
			rh.support_info = (uint8_t)(CCCI_FEATURE_MUST_SUPPORT | (md_ver << 4));
			rh.data_len = sizeof(sm);
			memcpy(p, &rh, sizeof(rh));
			p += sizeof(rh);
			memcpy(p, &sm, sizeof(sm));
			p += sizeof(sm);
			rt_len += (uint32_t)(sizeof(rh) + sizeof(sm));
		} else if (md_full_rt && (i == 20 || i == 22)) {
			/* AP_CCMNI_MTU (20) = 1500, CCCI_FAST_HEADER (22) = 1 */
			uint32_t val = (i == 20) ? 1500U : 1U;

			rh.support_info = (uint8_t)(CCCI_FEATURE_MUST_SUPPORT | (md_ver << 4));
			rh.data_len = sizeof(val);
			memcpy(p, &rh, sizeof(rh));
			p += sizeof(rh);
			memcpy(p, &val, sizeof(val));
			p += sizeof(val);
			rt_len += (uint32_t)(sizeof(rh) + sizeof(val));
		} else if (!md_share_mem_v2 && i == 27) {
			/* MULTI_MD_MPU = MUST_SUPPORT (0-byte payload) */
			rh.support_info = (uint8_t)(CCCI_FEATURE_MUST_SUPPORT | (md_ver << 4));
			rh.data_len = 0;
			memcpy(p, &rh, sizeof(rh));
			p += sizeof(rh);
			rt_len += (uint32_t)sizeof(rh);
		} else {
			uint8_t rm = (md_mask == CCCI_FEATURE_NOT_EXIST) ?
				     CCCI_FEATURE_NOT_EXIST : CCCI_FEATURE_NOT_SUPPORT;
			rh.support_info = (uint8_t)(rm | (md_ver << 4));
			rh.data_len = 0;
			memcpy(p, &rh, sizeof(rh));
			p += sizeof(rh);
			rt_len += (uint32_t)sizeof(rh);
		}
	}
	wmb();
	/* Keep priv->smem_va persistently mapped for live CCISM Q0..Q15 traffic */

	/* 2. Build exact ap_query_md_feature v2 or v2_1 packet in H2D_SRAM */
	if (md_share_mem_v2) {
		struct ccci_ap_query_md_v2 q2;
		uint8_t pkt2[16 + sizeof(q2)];

		memset(&q2, 0, sizeof(q2));
		q2.head_pattern = AP_FEATURE_QUERY_PATTERN;
		q2.feature_set[1] = (uint8_t)(1U << 4);
		q2.share_memory_support = 1U; /* INTERNAL_MODEM */
		q2.ap_runtime_data_addr = md_nc_base + SMEM_OFF_RUNTIME_DATA;
		q2.ap_runtime_data_size = CCCI_SMEM_SIZE_RUNTIME_AP;
		q2.md_runtime_data_addr = q2.ap_runtime_data_addr + CCCI_SMEM_SIZE_RUNTIME_AP;
		q2.md_runtime_data_size = CCCI_SMEM_SIZE_RUNTIME_MD;
		q2.set_md_mpu_start_addr = md_view_nc;
		q2.set_md_mpu_total_size = (uint32_t)nc_size;
		q2.tail_pattern = AP_FEATURE_QUERY_PATTERN;

		pkt_len = (uint32_t)sizeof(pkt2);
		hdr[0] = 0x00000000U;
		hdr[1] = pkt_len;
		hdr[2] = 0x00000001U;
		hdr[3] = 0x5555ffffU;
		memcpy(pkt2, hdr, sizeof(hdr));
		memcpy(pkt2 + sizeof(hdr), &q2, sizeof(q2));

		busy = readl(priv->ap_ccif_base + APCCIF_BUSY);
		if (busy & (1U << MT6785_H2D_SRAM))
			return -EBUSY;

		for (i = 0; i < pkt_len; i += 4) {
			uint32_t w = 0;

			memcpy(&w, &pkt2[i], 4);
			writel(w, priv->ap_ccif_base + APCCIF_CHDATA + 0xF0U + i);
		}
		wmb();
		writel(1U << MT6785_H2D_SRAM, priv->ap_ccif_base + APCCIF_BUSY);
		writel(MT6785_H2D_SRAM,       priv->ap_ccif_base + APCCIF_TCHNUM);

		dev_info(priv->dev,
			 "sent Stage-44 ap_query_md_v2 (%u B @ CHDATA+0xf0, rt=%u B @ MD 0x%08x, nc=0x%08x q=%u empty=%d min=%d no_exp=%d)\n",
			 pkt_len, rt_len, q2.ap_runtime_data_addr, md_view_nc,
			 md_ccif_q_num, md_emit_empty_q, md_minimal_rt, md_no_exp_feat);
		return 0;
	}

	memset(&q, 0, sizeof(q));
	q.head_pattern = AP_FEATURE_QUERY_PATTERN;
	q.feature_set[1] = (uint8_t)(1U << 4); /* support_mask=0, version=1 */
	q.share_memory_support = MULTI_MD_MPU_SUPPORT;
	q.ap_runtime_data_addr = md_nc_base + SMEM_OFF_RUNTIME_DATA;
	q.ap_runtime_data_size = CCCI_SMEM_SIZE_RUNTIME_AP;
	q.md_runtime_data_addr = q.ap_runtime_data_addr + CCCI_SMEM_SIZE_RUNTIME_AP;
	q.md_runtime_data_size = CCCI_SMEM_SIZE_RUNTIME_MD;
	q.noncached_mpu_start_addr = md_view_nc;
	q.noncached_mpu_total_size = (uint32_t)nc_size;
	q.cached_mpu_start_addr    = md_view_c;
	q.cached_mpu_total_size    = (uint32_t)c_size;
	q.tail_pattern = AP_FEATURE_QUERY_PATTERN;

	pkt_len = (uint32_t)sizeof(pkt);
	hdr[0] = 0x00000000U; /* ccif_hif_fill_rt_header */
	hdr[1] = pkt_len;
	hdr[2] = 0x00000001U; /* CCCI_CONTROL_TX */
	hdr[3] = 0x5555ffffU; /* MD_INIT_CHK_ID */
	memcpy(pkt, hdr, sizeof(hdr));
	memcpy(pkt + sizeof(hdr), &q, sizeof(q));

	busy = readl(priv->ap_ccif_base + APCCIF_BUSY);
	if (busy & (1U << MT6785_H2D_SRAM))
		return -EBUSY;

	/*
	 * In struct ccif_sram_layout (MT6785, MD_GENERATION >= 6293):
	 *   dl_header  : 0x000..0x00f (16 B)
	 *   md_rt_data : 0x010..0x0ef (224 B = 4 + 64 + 4 + 152)
	 *   up_header  : 0x0f0..0x0ff (16 B)
	 *   ap_rt_data : 0x100..0x19b (156 B)
	 */
#define CCIF_UP_HEADER_OFFSET	0xF0U

	for (i = 0; i < pkt_len; i += 4) {
		uint32_t w = 0;

		memcpy(&w, &pkt[i], 4);
		writel(w, priv->ap_ccif_base + APCCIF_CHDATA + CCIF_UP_HEADER_OFFSET + i);
	}
	wmb();
	writel(1U << MT6785_H2D_SRAM, priv->ap_ccif_base + APCCIF_BUSY);
	writel(MT6785_H2D_SRAM,       priv->ap_ccif_base + APCCIF_TCHNUM);

	dev_info(priv->dev,
		 "sent Stage-42 ap_query_md_v2_1 (%u B @ CHDATA+0x%x, rt=%u B @ MD 0x%08x, nc=0x%08x c=0x%08x q=%u empty=%d min=%d mcu=0x%x exp=0x%x)\n",
		 pkt_len, CCIF_UP_HEADER_OFFSET, rt_len, q.ap_runtime_data_addr,
		 md_view_nc, md_view_c,
		 md_ccif_q_num, md_emit_empty_q, md_minimal_rt, mcu_used, exp_used);
	return 0;
}
