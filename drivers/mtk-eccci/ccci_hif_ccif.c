// SPDX-License-Identifier: GPL-2.0-only
/*
 * MediaTek MT6785 (begonia) CCIF0 Stage-3 Safe Read-Only Register Probe
 *
 * Maps ONLY when explicitly enabled via module parameter (map_ccif_ro=1)
 * and ONLY performs ioread32() on AP_CCIF0 / MD1_CFG_BOOT_STATS.
 * Never writes to hardware registers in Stage 3.
 */

#include <linux/io.h>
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
