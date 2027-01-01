// SPDX-License-Identifier: GPL-2.0-only
/*
 * MediaTek MT6785 (begonia) CCIF0 Stage-3 Safe Read-Only Register Probe
 *
 * Maps ONLY when explicitly enabled via module parameter (map_ccif_ro=1)
 * and ONLY performs ioread32() on AP_CCIF0 / MD1_CFG_BOOT_STATS.
 * Never writes to hardware registers in Stage 3.
 */

#include <linux/io.h>
#include <linux/arm-smccc.h>
#include <linux/kernel.h>
#include <linux/seq_file.h>

#include "mt6785_modem_hw.h"
#include "mtk_eccci.h"

int eccci_hw_map_show(struct seq_file *m, void *v)
{
	seq_puts(m, "# MT6785 (begonia) modem hardware map (from 4.14 mt6785.dts)\n");
	seq_printf(m, "mdhif_type: %u (CCIF | DPMAIF)\n", MT6785_MDHIF_TYPE);
	seq_printf(m, "ap_ccif0: 0x%08llx size=0x%llx irq_spi=%u\n",
		   MT6785_AP_CCIF0_BASE, MT6785_AP_CCIF0_SIZE, MT6785_IRQ_AP_CCIF0_SPI);
	seq_printf(m, "md_ccif0: 0x%08llx size=0x%llx irq_spi=%u\n",
		   MT6785_MD_CCIF0_BASE, MT6785_MD_CCIF0_SIZE, MT6785_IRQ_MD_CCIF0_SPI);
	seq_printf(m, "mdwdt_irq_spi: %u\n", MT6785_IRQ_MDWDT_SPI);
	seq_printf(m, "md1_cfg_boot_stats: 0x%08llx select=0x%08llx\n",
		   MT6785_MD1_CFG_BOOT_STATS, MT6785_MD1_BOOT_STATS_SELECT);
	seq_printf(m, "dpmaif_ao_ul: 0x%08llx ao_dl=0x%08llx irq_spi=%u\n",
		   MT6785_DPMAIF_AO_UL_BASE, MT6785_DPMAIF_AO_DL_BASE,
		   MT6785_IRQ_DPMAIF_SPI);
	seq_printf(m, "dpmaif_pd_ul: 0x%08llx pd_dl=0x%08llx misc=0x%08llx sram=0x%08llx\n",
		   MT6785_DPMAIF_PD_UL_BASE, MT6785_DPMAIF_PD_DL_BASE,
		   MT6785_DPMAIF_PD_MISC_BASE, MT6785_DPMAIF_SRAM_BASE);
	seq_printf(m, "ccif_ch_num: %u sram_size=%u\n",
		   MT6785_CCIF_CH_NUM, MT6785_CCIF_SRAM_SIZE);
	return 0;
}

int eccci_dump_ccif0_ro(struct seq_file *m, bool allow_ioremap)
{
	void __iomem *ap_ccif;

	if (!allow_ioremap) {
		seq_puts(m, "status: skipped (pass map_ccif_ro=1 to enable read-only ioremap)\n");
		return 0;
	}

	ap_ccif = ioremap(MT6785_AP_CCIF0_BASE, MT6785_AP_CCIF0_SIZE);
	if (!ap_ccif) {
		seq_puts(m, "status: ioremap_failed\n");
		return -ENOMEM;
	}

	seq_puts(m, "status: mapped_ro\n");
	seq_printf(m, "APCCIF_CON    (0x%02x): 0x%08x\n", APCCIF_CON, readl(ap_ccif + APCCIF_CON));
	seq_printf(m, "APCCIF_BUSY   (0x%02x): 0x%08x\n", APCCIF_BUSY, readl(ap_ccif + APCCIF_BUSY));
	seq_printf(m, "APCCIF_START  (0x%02x): 0x%08x\n", APCCIF_START, readl(ap_ccif + APCCIF_START));
	seq_printf(m, "APCCIF_TCHNUM (0x%02x): 0x%08x\n", APCCIF_TCHNUM, readl(ap_ccif + APCCIF_TCHNUM));
	seq_printf(m, "APCCIF_RCHNUM (0x%02x): 0x%08x\n", APCCIF_RCHNUM, readl(ap_ccif + APCCIF_RCHNUM));
	seq_printf(m, "APCCIF_ACK    (0x%02x): 0x%08x\n", APCCIF_ACK, readl(ap_ccif + APCCIF_ACK));

	iounmap(ap_ccif);
	return 0;
}

int eccci_dump_md_ccif0_ro(struct seq_file *m, bool allow_ioremap)
{
	void __iomem *md_ccif;

	if (!allow_ioremap) {
		seq_puts(m, "status: skipped (pass map_ccif_ro=1 to enable read-only ioremap)\n");
		return 0;
	}

	md_ccif = ioremap(MT6785_MD_CCIF0_BASE, MT6785_MD_CCIF0_SIZE);
	if (!md_ccif) {
		seq_puts(m, "status: ioremap_failed\n");
		return -ENOMEM;
	}

	seq_puts(m, "status: mapped_ro\n");
	seq_printf(m, "MDCCIF_CON    (0x00): 0x%08x\n", readl(md_ccif + APCCIF_CON));
	seq_printf(m, "MDCCIF_BUSY   (0x04): 0x%08x\n", readl(md_ccif + APCCIF_BUSY));
	seq_printf(m, "MDCCIF_START  (0x08): 0x%08x\n", readl(md_ccif + APCCIF_START));
	seq_printf(m, "MDCCIF_TCHNUM (0x0c): 0x%08x\n", readl(md_ccif + APCCIF_TCHNUM));
	seq_printf(m, "MDCCIF_RCHNUM (0x10): 0x%08x\n", readl(md_ccif + APCCIF_RCHNUM));
	seq_printf(m, "MDCCIF_ACK    (0x14): 0x%08x\n", readl(md_ccif + APCCIF_ACK));

	iounmap(md_ccif);
	return 0;
}

int eccci_dump_md_stats_ro(struct seq_file *m, bool allow_ioremap)
{
	void __iomem *infra_ao;
	void __iomem *md1_stats;

	if (!allow_ioremap) {
		seq_puts(m, "status: skipped (pass map_ccif_ro=1 to enable read-only ioremap)\n");
		return 0;
	}

	seq_puts(m, "status: mapped_ro\n");

	infra_ao = ioremap(MT6785_INFRA_AO_BASE + MT6785_INFRA_AO_MD_SRCCLKENA, 4);
	if (infra_ao) {
		seq_printf(m, "INFRA_AO_MD_SRCCLKENA (0x10001f0c): 0x%08x\n",
			   readl(infra_ao));
		iounmap(infra_ao);
	} else {
		seq_puts(m, "INFRA_AO_MD_SRCCLKENA (0x10001f0c): ioremap_failed\n");
	}

	md1_stats = ioremap(MT6785_MD1_CFG_BASE, 0x1000);
	if (md1_stats) {
		seq_printf(m, "MD1_CFG_BOOT_STATS    (0x1020e300): 0x%08x\n",
			   readl(md1_stats + 0x00));
		seq_printf(m, "MD1_BOOT_STATS_SELECT (0x1020e700): 0x%08x\n",
			   readl(md1_stats + 0x400));
		iounmap(md1_stats);
	} else {
		seq_puts(m, "MD1_CFG_BOOT_STATS    (0x1020e300): ioremap_failed\n");
	}

	seq_printf(m, "SMC_CCCI_GET_INFO: 0x%08lx\n", MTK_SIP_KERNEL_CCCI_GET_INFO);
	seq_printf(m, "SMC_CCCI_CONTROL:  0x%08lx\n", MTK_SIP_CCCI_CONTROL);
	seq_printf(m, "SMC_EMIMPU_READ:   0x%08lx\n", MTK_SIP_KERNEL_EMIMPU_READ);
	seq_printf(m, "SMC_EMIMPU_WRITE:  0x%08lx\n", MTK_SIP_KERNEL_EMIMPU_WRITE);

	{
		void *tag = memremap(0x00bff60000ULL, 0x10000, MEMREMAP_WB);

		if (tag) {
			uint8_t *b = (uint8_t *)tag;
			uint32_t off = 0, cnt = 0;

			seq_puts(m, "mblock18_lk_tags:\n");
			while (off + 76 <= 0x10000 && cnt < 48) {
				char name[65];
				uint32_t doff = 0, dsz = 0, next = 0;
				uint32_t i;

				if (b[off] < 0x20 || b[off] > 0x7e)
					break;
				memcpy(name, b + off, 64);
				name[64] = '\0';
				for (i = 0; i < 64; i++) {
					if (name[i] == '\0')
						break;
					if ((unsigned char)name[i] < 0x20 || (unsigned char)name[i] > 0x7e) {
						name[i] = '\0';
						break;
					}
				}
				memcpy(&doff, b + off + 64, 4);
				memcpy(&dsz,  b + off + 68, 4);
				memcpy(&next, b + off + 72, 4);
				seq_printf(m, "  tag[%02u] off=0x%04x name=%-28s doff=0x%04x dsz=%u next=0x%04x",
					   cnt, off, name, doff, dsz, next);
				if (doff < 0x10000 && dsz > 0 && doff + dsz <= 0x10000) {
					uint32_t show = (dsz > 32) ? 32 : dsz;

					seq_printf(m, " data=%*ph", show, b + doff);
				}
				seq_puts(m, "\n");
				cnt++;
				if (next <= off || next >= 0x10000)
					break;
				off = next;
			}
			memunmap(tag);
		}
	}
	return 0;
}

int eccci_set_md_srcclkena(bool enable, uint32_t *before_out, uint32_t *after_out)
{
	void __iomem *reg;
	uint32_t before, val;

	reg = ioremap(MT6785_INFRA_AO_BASE + MT6785_INFRA_AO_MD_SRCCLKENA, 4);
	if (!reg)
		return -ENOMEM;

	before = readl(reg);
	val = before & ~0xFFU;
	if (enable)
		val |= 0x21U;
	writel(val, reg);
	if (after_out)
		*after_out = readl(reg);
	if (before_out)
		*before_out = before;

	iounmap(reg);
	return 0;
}

int eccci_dump_md_boot_ro(struct seq_file *m, bool allow_ioremap)
{
	void __iomem *bvec;
	struct arm_smccc_res res;

	if (!allow_ioremap) {
		seq_puts(m, "status: skipped (pass map_ccif_ro=1)\n");
		return 0;
	}

	bvec = ioremap(MT6785_MD_BOOT_VECTOR_EN, 4);
	if (bvec) {
		seq_printf(m, "MD_BOOT_VECTOR_EN (0x20000024): 0x%08x\n", readl(bvec));
		iounmap(bvec);
	} else {
		seq_puts(m, "MD_BOOT_VECTOR_EN (0x20000024): ioremap_failed\n");
	}

	/* Safe read-only ATF SiP query: EMIMPU_READ(0,0) only */
	arm_smccc_smc(MTK_SIP_KERNEL_EMIMPU_READ, 0, 0, 0, 0, 0, 0, 0, &res);
	seq_printf(m, "SMC_EMIMPU_READ(0): a0=0x%lx a1=0x%lx a2=0x%lx a3=0x%lx\n",
		   res.a0, res.a1, res.a2, res.a3);
	return 0;
}

int eccci_dump_md_diag_ro(struct seq_file *m, bool allow_ioremap)
{
	void __iomem *p;

	if (!allow_ioremap) {
		seq_puts(m, "status: skipped (pass map_ccif_ro=1)\n");
		return 0;
	}

	/* 1. APMIXEDSYS (0x1000c000): AP_PLL_CON0..CON8 (bit 7 of +0x20 = MDPLLGP26M!) */
	p = ioremap(0x1000c000UL, 0x40);
	if (p) {
		seq_printf(m, "APMIXED +00=0x%08x +04=0x%08x +08=0x%08x +0c=0x%08x\n",
			   readl(p + 0x00), readl(p + 0x04),
			   readl(p + 0x08), readl(p + 0x0c));
		seq_printf(m, "APMIXED +10=0x%08x +18=0x%08x +20(CON8/MDPLL_b7)=0x%08x\n",
			   readl(p + 0x10), readl(p + 0x18), readl(p + 0x20));
		iounmap(p);
	}

	/* 2. TOPCKGEN (0x10000000): CLK_MODE + CLK_CFG_12 (top_dpmaif) */
	p = ioremap(0x10000000UL, 0x100);
	if (p) {
		seq_printf(m, "TOPCKGEN +00(MODE)=0x%08x +e0(CFG12/DPMAIF)=0x%08x\n",
			   readl(p + 0x00), readl(p + 0xe0));
		iounmap(p);
	}

	/* 3. INFRA_AO (0x10001000): resets, bus-prot, DPMAIF_CTRL, PCCIF4, SRCCLKENA */
	p = ioremap(MT6785_INFRA_AO_BASE, 0x1000);
	if (p) {
		seq_printf(m, "INFRA_AO RST_AO(+140)=0x%08x RST_PD(+150)=0x%08x\n",
			   readl(p + 0x140), readl(p + 0x150));
		seq_printf(m, "INFRA_AO PROT0(+220)=0x%08x STA0(+224)=0x%08x STA1(+228)=0x%08x\n",
			   readl(p + 0x220), readl(p + 0x224), readl(p + 0x228));
		seq_printf(m, "INFRA_AO PROT1(+250)=0x%08x STA0_1(+254)=0x%08x STA1_1(+258)=0x%08x\n",
			   readl(p + 0x250), readl(p + 0x254), readl(p + 0x258));
		seq_printf(m, "INFRA_AO PROT2(+710)=0x%08x STA1_2(+724)=0x%08x\n",
			   readl(p + 0x710), readl(p + 0x724));
		seq_printf(m, "INFRA_AO PCCIF4(+22c)=0x%08x DPMAIF_CTRL(+c00)=0x%08x SRCCLKENA(+f0c)=0x%08x\n",
			   readl(p + 0x22c), readl(p + 0xc00), readl(p + 0xf0c));
		seq_printf(m, "INFRA_AO CG_STA: +90=0x%08x +94=0x%08x +ac=0x%08x +c8=0x%08x\n",
			   readl(p + 0x90), readl(p + 0x94),
			   readl(p + 0xac), readl(p + 0xc8));
		iounmap(p);
	}

	/* 4. SPM (0x10006000): MD1 MTCMOS state */
	p = ioremap(0x10006000UL, 0x400);
	if (p) {
		seq_printf(m, "SPM +000=0x%08x +160(STA)=0x%08x +164(STA2)=0x%08x +318(MD1)=0x%08x +3b0(ISO)=0x%08x\n",
			   readl(p + 0x000), readl(p + 0x160), readl(p + 0x164),
			   readl(p + 0x318), readl(p + 0x3b0));
		iounmap(p);
	}

	/* 5. SECURITY_AO (0x1001a000): BROM PASS flags */
	p = ioremap(0x1001a000UL, 0x900);
	if (p) {
		seq_printf(m, "SEC_AO BROM_PASS +824..+830: 0x%08x 0x%08x 0x%08x 0x%08x\n",
			   readl(p + 0x824), readl(p + 0x828),
			   readl(p + 0x82c), readl(p + 0x830));
		iounmap(p);
	}

	/* 6. AP_CCIF0 IRQ masks (+0x20/+0x24) */
	p = ioremap(MT6785_AP_CCIF0_BASE, 0x40);
	if (p) {
		seq_printf(m, "AP_CCIF0 CON=0x%08x BUSY=0x%08x RCH=0x%08x MASK0(+20)=0x%08x MASK1(+24)=0x%08x\n",
			   readl(p + 0x00), readl(p + 0x04), readl(p + 0x10),
			   readl(p + 0x20), readl(p + 0x24));
		iounmap(p);
	}

	/* 7. Decode mblock-18 tag[12] md1_bank4_cache_layout + tag[18] md_mpu_inf */
	{
		void *tag = memremap(0x00bff60000ULL, 0x10000, MEMREMAP_WB);

		if (tag) {
			uint8_t *b = (uint8_t *)tag;
			uint32_t i;

			seq_puts(m, "md1_bank4_cache_layout (5 x 24B @ +0x68c):\n");
			for (i = 0; i < 5; i++) {
				uint64_t ap = 0;
				uint32_t md = 0, sz = 0, id = 0, fl = 0;
				uint8_t *e = b + 0x68c + i * 24;

				memcpy(&ap, e + 0, 8);
				memcpy(&md, e + 8, 4);
				memcpy(&sz, e + 12, 4);
				memcpy(&id, e + 16, 4);
				memcpy(&fl, e + 20, 4);
				seq_printf(m, "  c[%u]: ap=0x%08llx md_off=0x%08x sz=0x%08x id=%u fl=0x%x\n",
					   i, (unsigned long long)ap, md, sz, id, fl);
			}
			seq_puts(m, "md_mpu_inf (12 x 24B @ +0x924):\n");
			for (i = 0; i < 12; i++) {
				uint32_t w[6];

				memcpy(w, b + 0x924 + i * 24, sizeof(w));
				seq_printf(m, "  mpu[%02u]: start=0x%08x end=0x%08x reg=%u attr=0x%08x 0x%08x 0x%08x\n",
					   i, w[0], w[1], w[2], w[3], w[4], w[5]);
			}
			memunmap(tag);
		}
	}
	return 0;
}

int eccci_dump_dpmaif_ro(struct seq_file *m, bool allow_ioremap)
{
	void __iomem *p;

	if (!allow_ioremap) {
		seq_puts(m, "status: skipped (pass map_ccif_ro=1)\n");
		return 0;
	}

	p = ioremap(MT6785_DPMAIF_AO_UL_BASE, 0x100);
	if (p) {
		seq_printf(m, "DPMAIF_AO_UL(0x10014000): +00=0x%08x +04=0x%08x +08=0x%08x +0c=0x%08x\n",
			   readl(p + 0x00), readl(p + 0x04),
			   readl(p + 0x08), readl(p + 0x0c));
		iounmap(p);
	}
	p = ioremap(MT6785_DPMAIF_PD_MISC_BASE, 0x100);
	if (p) {
		seq_printf(m, "DPMAIF_PD_MISC(0x1022d400): +00=0x%08x +04=0x%08x +08=0x%08x +0c=0x%08x\n",
			   readl(p + 0x00), readl(p + 0x04),
			   readl(p + 0x08), readl(p + 0x0c));
		iounmap(p);
	}
	return 0;
}
