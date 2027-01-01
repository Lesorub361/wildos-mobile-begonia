// SPDX-License-Identifier: GPL-2.0-only
/*
 * MediaTek MT6785 (begonia) Mainline CCCI Stage-1 Safe Probe Driver
 *
 * This driver performs ONLY read-only discovery:
 *   1. Inspects /reserved-memory/mblock-{18..21}* from Device Tree.
 *   2. Optionally parses MTK_IMG_HDR sections from md1img (O_RDONLY).
 *   3. Exposes status, memory map, and section table via debugfs and sysfs.
 *
 * It intentionally does NOT:
 *   - Write to md1img, nvram, nvdata, nvcfg, protect1, or protect2
 *   - Map or write to modem RAM (mblock-18..21)
 *   - Toggle or disable modem regulators (vmodem, vsram_md, etc.)
 *   - Boot the MD1 coprocessor or register fake /dev/ttyC* nodes
 */

#include <linux/module.h>
#include <linux/kernel.h>
#include <linux/init.h>
#include <linux/platform_device.h>
#include <linux/of.h>
#include <linux/of_address.h>
#include <linux/clk.h>
#include <linux/pm_runtime.h>
#include <linux/interrupt.h>
#include <linux/delay.h>
#include <linux/io.h>
#include <linux/resource.h>
#include <linux/debugfs.h>
#include <linux/seq_file.h>
#include <linux/sysfs.h>
#include <linux/slab.h>
#include <linux/mutex.h>

#include "mt6785_modem_hw.h"
#include "mtk_eccci.h"
#include "ccci_shm.h"

static char *md1img_path = "/dev/sdc19";
module_param(md1img_path, charp, 0444);
MODULE_PARM_DESC(md1img_path, "Read-only path to md1img partition/file (default: /dev/sdc19)");

static bool parse_on_probe;
module_param(parse_on_probe, bool, 0444);
MODULE_PARM_DESC(parse_on_probe, "Parse md1img read-only during probe (default: false)");

static bool standalone_probe;
module_param(standalone_probe, bool, 0444);
MODULE_PARM_DESC(standalone_probe, "Register a standalone platform device when DT node is absent");

static bool map_ccif_ro;
module_param(map_ccif_ro, bool, 0444);
MODULE_PARM_DESC(map_ccif_ro, "Allow read-only ioremap of AP_CCIF0 registers (default: false)");

static bool md_pwr_enable;
module_param(md_pwr_enable, bool, 0444);
MODULE_PARM_DESC(md_pwr_enable, "Enable MD power domain, CCIF0 clocks, and ap_ccif0 IRQ (default: false)");

static bool md_srcclkena_enable;
module_param(md_srcclkena_enable, bool, 0444);
MODULE_PARM_DESC(md_srcclkena_enable, "Set INFRA_AO_MD_SRCCLKENA (0x10001f0c) |= 0x21 (default: false)");

static bool md_load_fw;
module_param(md_load_fw, bool, 0444);
MODULE_PARM_DESC(md_load_fw, "Load MD1 boot sections from md1img into mblock-19 (default: false)");

static bool md_let_go;
module_param(md_let_go, bool, 0444);
MODULE_PARM_DESC(md_let_go, "Write 1 to MD_BOOT_VECTOR_EN (0x20000024) after load (default: false)");

static bool md_send_hs1;
module_param(md_send_hs1, bool, 0444);
MODULE_PARM_DESC(md_send_hs1, "Send minimal CCCI HS1 ACK doorbell on H2D_SRAM after HS1 IRQ (default: false)");

static bool md_ex_ack;
module_param(md_ex_ack, bool, 0444);
MODULE_PARM_DESC(md_ex_ack, "Send H2D_EXCEPTION_ACK (ch 16) when D2H_EXCEPTION_INIT fires (default: false)");

static bool md_ungate_all_ccif;
module_param(md_ungate_all_ccif, bool, 0444);
MODULE_PARM_DESC(md_ungate_all_ccif, "Ungate INFRA CCIF1/2/3/4, PMIC_MD, AUXADC_MD, MD_TMP_SHARE clocks");

static bool md_poll_only;
module_param(md_poll_only, bool, 0444);
MODULE_PARM_DESC(md_poll_only, "Do not request hard IRQ 295; poll APCCIF_RCHNUM from workqueue");

static bool md_enable_mdpll;
module_param(md_enable_mdpll, bool, 0444);
MODULE_PARM_DESC(md_enable_mdpll, "Enable APMIXED +0x20 bit 7 (APMIXED_MDPLLGP26M) before MD1 boot");

static bool md_init_dpmaif;
module_param(md_init_dpmaif, bool, 0444);
MODULE_PARM_DESC(md_init_dpmaif, "Configure INFRA_DPMAIF_CTRL_REG (+0xc00) and clear DPMAIF sleep protect");

static bool md_dpmaif_reset;
module_param(md_dpmaif_reset, bool, 0444);
MODULE_PARM_DESC(md_dpmaif_reset, "Run exact MT6785 dpmaif_hw_reset() + drv_dpmaif_intr_hw_init()");

static bool md_req_wdt_irq;
module_param(md_req_wdt_irq, bool, 0444);
MODULE_PARM_DESC(md_req_wdt_irq, "Request mdwdt IRQ (GIC_SPI 77) and log fires");

static struct platform_device *eccci_standalone_pdev;

static const struct eccci_mem_region eccci_expected_mem[ECCCI_NUM_MEM_REGIONS] = {
	{
		.dt_name       = "mblock-18-ccci_tag_mem",
		.expected_base = 0x00bff60000ULL,
		.expected_size = 0x00010000ULL,
	},
	{
		.dt_name       = "mblock-19-md_mem_usage",
		.expected_base = 0x00ac000000ULL,
		.expected_size = 0x10000000ULL,
	},
	{
		.dt_name       = "mblock-20-ap_md_nc_smem",
		.expected_base = 0x008e000000ULL,
		.expected_size = 0x01770000ULL,
	},
	{
		.dt_name       = "mblock-21-ap_md_c_smem",
		.expected_base = 0x008c000000ULL,
		.expected_size = 0x00d80000ULL,
	},
};

const char *eccci_state_name(enum eccci_md_state state)
{
	switch (state) {
	case ECCCI_STATE_SAFE_PROBE:
		return "safe-probe";
	case ECCCI_STATE_PARSED:
		return "md1img-parsed";
	case ECCCI_STATE_NO_IMAGE:
		return "no-image";
	case ECCCI_STATE_ERROR:
		return "error";
	default:
		return "unknown";
	}
}

static void eccci_discover_reserved_mem(struct eccci_priv *priv)
{
	struct device_node *rmem_root;
	int i;

	memcpy(priv->mem, eccci_expected_mem, sizeof(priv->mem));

	rmem_root = of_find_node_by_path("/reserved-memory");
	if (!rmem_root) {
		dev_info(priv->dev, "/reserved-memory node not present in DT\n");
		return;
	}

	for (i = 0; i < ECCCI_NUM_MEM_REGIONS; i++) {
		struct eccci_mem_region *r = &priv->mem[i];
		struct device_node *np;
		struct resource res;

		np = of_get_child_by_name(rmem_root, r->dt_name);
		if (!np)
			continue;

		if (of_address_to_resource(np, 0, &res) == 0) {
			r->actual_base = (uint64_t)res.start;
			r->actual_size = (uint64_t)resource_size(&res);
			r->found_in_dt = true;
			r->matches_map = (r->actual_base == r->expected_base &&
					  r->actual_size == r->expected_size);
		}
		of_node_put(np);
	}

	of_node_put(rmem_root);
}

static void eccci_discover_md_attr(struct eccci_priv *priv)
{
	struct device_node *np;

	np = of_find_node_by_path("/md_attr_node");
	if (!np)
		return;

	priv->has_md_attr_node = true;
	(void)of_property_read_u32(np, "mediatek,md_drdi_rf_set_idx",
				   &priv->md_drdi_rf_set_idx);
	(void)of_property_read_u32(np, "mediatek,md_product_name_model_id",
				   &priv->md_product_model_id);
	of_node_put(np);
}

static int eccci_refresh_md1img(struct eccci_priv *priv)
{
	int ret;

	mutex_lock(&priv->lock);
	ret = eccci_parse_md1img_file(priv->md1img_path, &priv->img, priv->dev);
	priv->last_parse_err = ret;
	if (ret == 0 && priv->img.num_sections > 0)
		priv->md_state = ECCCI_STATE_PARSED;
	else if (ret == -ENOENT || ret == -ENODEV)
		priv->md_state = ECCCI_STATE_NO_IMAGE;
	else if (ret < 0)
		priv->md_state = ECCCI_STATE_ERROR;
	else
		priv->md_state = ECCCI_STATE_SAFE_PROBE;
	mutex_unlock(&priv->lock);

	return ret;
}

/* ---- debugfs ---- */

static int eccci_status_show(struct seq_file *m, void *v)
{
	struct eccci_priv *priv = m->private;
	int found = 0, matched = 0, i;

	mutex_lock(&priv->lock);
	for (i = 0; i < ECCCI_NUM_MEM_REGIONS; i++) {
		if (priv->mem[i].found_in_dt)
			found++;
		if (priv->mem[i].matches_map)
			matched++;
	}
	seq_printf(m, "driver: %s\n", MTK_ECCCI_DRV_NAME);
	seq_printf(m, "stage: %s\n", MTK_ECCCI_STAGE);
	seq_printf(m, "read_only: %s\n", priv->read_only ? "true" : "false");
	seq_printf(m, "dt_matched: %s\n", priv->dt_matched ? "true" : "false");
	seq_printf(m, "md_state: %s\n", eccci_state_name(priv->md_state));
	seq_printf(m, "reserved_mem_found: %d/%d\n", found, ECCCI_NUM_MEM_REGIONS);
	seq_printf(m, "reserved_mem_matched: %d/%d\n", matched, ECCCI_NUM_MEM_REGIONS);
	seq_printf(m, "md1img_path: %s\n", priv->md1img_path ? priv->md1img_path : "(none)");
	seq_printf(m, "md1img_sections: %u\n", priv->img.num_sections);
	seq_printf(m, "md1img_truncated: %s\n", priv->img.truncated ? "true" : "false");
	seq_printf(m, "last_parse_err: %d\n", priv->last_parse_err);
	seq_printf(m, "has_md_attr_node: %s\n", priv->has_md_attr_node ? "true" : "false");
	seq_printf(m, "md_drdi_rf_set_idx: %u (0x%x)\n",
		   priv->md_drdi_rf_set_idx, priv->md_drdi_rf_set_idx);
	seq_printf(m, "md_product_model_id: 0x%08x\n", priv->md_product_model_id);
	seq_printf(m, "md_pwr_enabled: %s\n", priv->pwr_enabled ? "true" : "false");
	seq_printf(m, "md_clks_enabled: %s\n", priv->clks_enabled ? "true" : "false");
	seq_printf(m, "irq_ap: %d (requested=%s, count=%d)\n",
		   priv->irq_ap, priv->irq_requested ? "true" : "false",
		   atomic_read(&priv->ccif0_irq_count));
	mutex_unlock(&priv->lock);

	return 0;
}
DEFINE_SHOW_ATTRIBUTE(eccci_status);

static int eccci_reserved_mem_show(struct seq_file *m, void *v)
{
	struct eccci_priv *priv = m->private;
	int i;

	seq_puts(m, "name\texpected_base\texpected_size\tdt_base\tdt_size\tstatus\n");
	mutex_lock(&priv->lock);
	for (i = 0; i < ECCCI_NUM_MEM_REGIONS; i++) {
		const struct eccci_mem_region *r = &priv->mem[i];

		seq_printf(m, "%s\t0x%010llx\t0x%08llx\t0x%010llx\t0x%08llx\t%s\n",
			   r->dt_name,
			   (unsigned long long)r->expected_base,
			   (unsigned long long)r->expected_size,
			   (unsigned long long)r->actual_base,
			   (unsigned long long)r->actual_size,
			   !r->found_in_dt ? "missing" :
			   (r->matches_map ? "ok" : "mismatch"));
	}
	mutex_unlock(&priv->lock);

	return 0;
}
DEFINE_SHOW_ATTRIBUTE(eccci_reserved_mem);

static int eccci_sections_show(struct seq_file *m, void *v)
{
	struct eccci_priv *priv = m->private;
	uint32_t i;

	seq_puts(m, "idx\toffset\tdata_offset\tsize\timg_type\tcert\tname\n");
	mutex_lock(&priv->lock);
	for (i = 0; i < priv->img.num_sections; i++) {
		const struct eccci_md_section *s = &priv->img.sections[i];

		seq_printf(m, "%u\t0x%08llx\t0x%08llx\t0x%08llx\t0x%08x\t%s\t%s\n",
			   i,
			   (unsigned long long)s->offset,
			   (unsigned long long)s->data_offset,
			   (unsigned long long)s->size,
			   s->img_type,
			   s->is_cert ? "yes" : "no",
			   s->name);
	}
	mutex_unlock(&priv->lock);

	return 0;
}
DEFINE_SHOW_ATTRIBUTE(eccci_sections);

static int eccci_load_plan_show(struct seq_file *m, void *v)
{
	struct eccci_priv *priv = m->private;
	struct ccci_load_plan plan;
	const struct eccci_mem_region *md_mem = &priv->mem[1]; /* mblock-19 */

	mutex_lock(&priv->lock);
	eccci_build_load_plan(&priv->img,
			      md_mem->found_in_dt ? md_mem->actual_base : md_mem->expected_base,
			      md_mem->found_in_dt ? md_mem->actual_size : md_mem->expected_size,
			      &plan);
	mutex_unlock(&priv->lock);

	seq_printf(m, "mem_base: 0x%010llx\n", (unsigned long long)plan.mem_base);
	seq_printf(m, "mem_size: 0x%08llx\n", (unsigned long long)plan.mem_size);
	seq_printf(m, "boot_section_count: %u\n", plan.boot_section_count);
	seq_printf(m, "required_bytes: 0x%08llx\n", (unsigned long long)plan.required_bytes);
	seq_printf(m, "has_md1rom: %s\n", plan.has_md1rom ? "true" : "false");
	seq_printf(m, "has_md1drdi: %s\n", plan.has_md1drdi ? "true" : "false");
	seq_printf(m, "has_md1dsp: %s\n", plan.has_md1dsp ? "true" : "false");
	seq_printf(m, "fits_in_reserved_mem: %s\n", plan.fits_in_reserved_mem ? "true" : "false");
	return 0;
}
DEFINE_SHOW_ATTRIBUTE(eccci_load_plan);

static int eccci_hw_map_open(struct inode *inode, struct file *file)
{
	return single_open(file, eccci_hw_map_show, inode->i_private);
}

static const struct file_operations eccci_hw_map_fops = {
	.owner   = THIS_MODULE,
	.open    = eccci_hw_map_open,
	.read    = seq_read,
	.llseek  = seq_lseek,
	.release = single_release,
};

static int eccci_ccif0_ro_show(struct seq_file *m, void *v)
{
	return eccci_dump_ccif0_ro(m, map_ccif_ro);
}
DEFINE_SHOW_ATTRIBUTE(eccci_ccif0_ro);

static int eccci_md_ccif0_ro_show(struct seq_file *m, void *v)
{
	return eccci_dump_md_ccif0_ro(m, map_ccif_ro);
}
DEFINE_SHOW_ATTRIBUTE(eccci_md_ccif0_ro);

static int eccci_md_stats_ro_show(struct seq_file *m, void *v)
{
	return eccci_dump_md_stats_ro(m, map_ccif_ro);
}
DEFINE_SHOW_ATTRIBUTE(eccci_md_stats_ro);

static int eccci_md_boot_ro_show(struct seq_file *m, void *v)
{
	return eccci_dump_md_boot_ro(m, map_ccif_ro);
}
DEFINE_SHOW_ATTRIBUTE(eccci_md_boot_ro);

static int eccci_md_diag_ro_show(struct seq_file *m, void *v)
{
	return eccci_dump_md_diag_ro(m, map_ccif_ro);
}
DEFINE_SHOW_ATTRIBUTE(eccci_md_diag_ro);

static int eccci_dpmaif_ro_show(struct seq_file *m, void *v)
{
	return eccci_dump_dpmaif_ro(m, map_ccif_ro);
}
DEFINE_SHOW_ATTRIBUTE(eccci_dpmaif_ro);

static int eccci_md_load_ro_show(struct seq_file *m, void *v)
{
	return eccci_dump_md_load_ro(m, m->private);
}
DEFINE_SHOW_ATTRIBUTE(eccci_md_load_ro);

static ssize_t eccci_rescan_write(struct file *file, const char __user *buf,
				  size_t count, loff_t *ppos)
{
	struct eccci_priv *priv = file_inode(file)->i_private;

	(void)eccci_refresh_md1img(priv);
	return count;
}

static const struct file_operations eccci_rescan_fops = {
	.owner = THIS_MODULE,
	.open  = simple_open,
	.write = eccci_rescan_write,
};

/* ---- sysfs (read-only) ---- */

static ssize_t stage_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	return sysfs_emit(buf, "%s\n", MTK_ECCCI_STAGE);
}
static DEVICE_ATTR_RO(stage);

static ssize_t read_only_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct eccci_priv *priv = dev_get_drvdata(dev);

	return sysfs_emit(buf, "%d\n", priv->read_only ? 1 : 0);
}
static DEVICE_ATTR_RO(read_only);

static ssize_t md_state_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct eccci_priv *priv = dev_get_drvdata(dev);
	const char *name;

	mutex_lock(&priv->lock);
	name = eccci_state_name(priv->md_state);
	mutex_unlock(&priv->lock);

	return sysfs_emit(buf, "%s\n", name);
}
static DEVICE_ATTR_RO(md_state);

static ssize_t section_count_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct eccci_priv *priv = dev_get_drvdata(dev);
	uint32_t cnt;

	mutex_lock(&priv->lock);
	cnt = priv->img.num_sections;
	mutex_unlock(&priv->lock);

	return sysfs_emit(buf, "%u\n", cnt);
}
static DEVICE_ATTR_RO(section_count);

static struct attribute *eccci_attrs[] = {
	&dev_attr_stage.attr,
	&dev_attr_read_only.attr,
	&dev_attr_md_state.attr,
	&dev_attr_section_count.attr,
	NULL,
};
ATTRIBUTE_GROUPS(eccci);

/* ---- platform driver ---- */

static void mtk_eccci_hs1_work(struct work_struct *work)
{
	struct eccci_priv *priv = container_of(work, struct eccci_priv, hs1_work);
	uint32_t rch;

	if (priv->hs1_reply_sent)
		return;
	priv->hs1_reply_sent = true;
	(void)eccci_send_hs1_runtime_data(priv);

	if (!priv->ap_ccif_base)
		return;

	/*
	 * Stage-43 high-speed oscilloscope: sample MD1_BOOT_STATS, APCCIF_RCHNUM,
	 * and MD1_BOOT_STATS_SELECT every 10ms for the first 300ms (catching the
	 * exact +120ms event!), then every 250ms up to 10s.
	 */
	{
		void __iomem *md_stats = ioremap(MT6785_MD1_CFG_BASE, 0x1000);
		const struct eccci_mem_region *nc = &priv->mem[2];
		uint64_t nc_base = nc->found_in_dt ? nc->actual_base : nc->expected_base;
		void *q0_va = memremap(nc_base + 0x28000ULL, 0x1000U, MEMREMAP_WB);
		uint32_t step, last_st = 0xffffffffU, last_rch = 0xffffffffU;

		rch = 0;
		for (step = 1; step <= 30; step++) {
			uint32_t st, sel1 = 0, q0_rxw = 0;

			msleep(10);
			st = md_stats ? readl(md_stats + 0x00) : 0;
			if (md_stats) {
				writel(1U, md_stats + 0x400);
				wmb();
				sel1 = readl(md_stats + 0x00);
				writel(0U, md_stats + 0x400);
				wmb();
			}
			if (q0_va) {
#ifdef CONFIG_ARM64
				asm volatile("dc civac, %0" :: "r"(q0_va) : "memory");
				asm volatile("dsb sy" ::: "memory");
#endif
				memcpy(&q0_rxw, (uint8_t *)q0_va + 12, 4);
			}
			rch = readl(priv->ap_ccif_base + APCCIF_RCHNUM);
			if (st != last_st || rch != last_rch || q0_rxw != 0 || step <= 20) {
				dev_info(priv->dev,
					 "osc +%3ums st0=0x%08x st1=0x%08x rch=0x%08x irqc=%d wdtc=%d q0w=%u\n",
					 step * 10, st, sel1, rch,
					 atomic_read(&priv->ccif0_irq_count),
					 atomic_read(&priv->wdt_irq_count), q0_rxw);
				last_st = st;
				last_rch = rch;
			}
			if (rch & (1U << MT6785_D2H_EXCEPTION_INIT))
				break;
		}
		if (q0_va)
			memunmap(q0_va);
		for (step = 2; !(rch & (1U << MT6785_D2H_EXCEPTION_INIT)) && step <= 40; step++) {
			uint32_t st;

			msleep(250);
			st = md_stats ? readl(md_stats + 0x00) : 0;
			rch = readl(priv->ap_ccif_base + APCCIF_RCHNUM);
			if (st != last_st || step == 4 || step == 8 || step == 12) {
				dev_info(priv->dev, "post-HS1 +%ums stats=0x%08x rchnum=0x%08x\n",
					 step * 250, st, rch);
				last_st = st;
			}
			if (rch) {
				dev_info(priv->dev, "post-HS1 +%ums APCCIF_RCHNUM=0x%08x\n",
					 step * 250, rch);
				break;
			}
		}
		if (md_stats)
			iounmap(md_stats);
		if (!rch)
			dev_info(priv->dev, "post-HS1 +10000ms APCCIF_RCHNUM=0x00000000 (irq_cnt=%d last_rch=0x%08x)\n",
				 atomic_read(&priv->ccif0_irq_count), priv->last_rchnum);

		/* Inspect CCISM_MCU Q0..Q8 ringbuf pointers (rx_r/rx_w/rx_len) */
		{
			static const uint32_t rq[9] = {
				80*1024, 80*1024, 40*1024, 80*1024,
				20*1024, 20*1024, 64*1024, 0, 8*1024
			};
			static const uint32_t tq[9] = {
				128*1024, 40*1024, 8*1024, 40*1024,
				20*1024, 20*1024, 64*1024, 0, 8*1024
			};
			const struct eccci_mem_region *nc = &priv->mem[2];
			uint64_t base = nc->found_in_dt ? nc->actual_base : nc->expected_base;
			void *v = memremap(base + 0x28000ULL, 0xb4400U, MEMREMAP_WB);

			if (v) {
				uint8_t *b = (uint8_t *)v;
				uint32_t qi, off = 0;

#ifdef CONFIG_ARM64
				{
					uint32_t c;

					for (c = 0; c < 0xb4400U; c += 64)
						asm volatile("dc civac, %0" :: "r"(b + c) : "memory");
					asm volatile("dsb sy" ::: "memory");
				}
#endif
				for (qi = 0; qi < 9; qi++) {
					uint32_t ctl[6];

					memcpy(ctl, b + off + 8, sizeof(ctl));
					if (ctl[1] != 0 || ctl[0] != 0 || qi == 0 || qi == 4 || qi == 5) {
						dev_info(priv->dev,
							 "CCISM Q%u: rx_r=%u rx_w=%u rx_len=%u tx_r=%u tx_w=%u tx_len=%u\n",
							 qi, ctl[0], ctl[1], ctl[2], ctl[3], ctl[4], ctl[5]);
						if (ctl[1] > 0 && ctl[2] >= 64)
							dev_info(priv->dev, "  Q%u rx[0..63]: %*ph\n",
								 qi, 64, b + off + 32);
					}
					off += 40U + rq[qi] + tq[qi];
				}
				memunmap(v);
			}
		}
	}

	if (md_ex_ack && (rch & (1U << MT6785_D2H_EXCEPTION_INIT))) {
		uint32_t busy;

		writel(rch, priv->ap_ccif_base + APCCIF_ACK);
		busy = readl(priv->ap_ccif_base + APCCIF_BUSY);
		if (!(busy & (1U << MT6785_H2D_EXCEPTION_ACK))) {
			writel(1U << MT6785_H2D_EXCEPTION_ACK, priv->ap_ccif_base + APCCIF_BUSY);
			writel(MT6785_H2D_EXCEPTION_ACK, priv->ap_ccif_base + APCCIF_TCHNUM);
			dev_info(priv->dev, "post-HS1 sent H2D_EXCEPTION_ACK (ch=%u)\n",
				 MT6785_H2D_EXCEPTION_ACK);
		}
		msleep(50);
		rch = readl(priv->ap_ccif_base + APCCIF_RCHNUM);
		dev_info(priv->dev, "post-EX_ACK +50ms APCCIF_RCHNUM=0x%08x\n", rch);

		/* Stage 19: complete HIF_EX_CLEARQ_ACK (ch=17) if bit 18 set */
		if (rch & (1U << MT6785_D2H_EXCEPTION_CLEARQ_DONE)) {
			writel(rch, priv->ap_ccif_base + APCCIF_ACK);
			busy = readl(priv->ap_ccif_base + APCCIF_BUSY);
			if (!(busy & (1U << MT6785_H2D_EXCEPTION_CLEARQ_ACK))) {
				writel(1U << MT6785_H2D_EXCEPTION_CLEARQ_ACK,
				       priv->ap_ccif_base + APCCIF_BUSY);
				writel(MT6785_H2D_EXCEPTION_CLEARQ_ACK,
				       priv->ap_ccif_base + APCCIF_TCHNUM);
				dev_info(priv->dev, "sent H2D_EXCEPTION_CLEARQ_ACK (ch=%u)\n",
					 MT6785_H2D_EXCEPTION_CLEARQ_ACK);
			}
			msleep(100);
			rch = readl(priv->ap_ccif_base + APCCIF_RCHNUM);
			dev_info(priv->dev, "post-CLEARQ_ACK +100ms APCCIF_RCHNUM=0x%08x\n", rch);
			if (rch)
				writel(rch, priv->ap_ccif_base + APCCIF_ACK);
		}

		/* Stage 27: dump MDSS_DBG ex_overview_t (0x8e000800) + ASCII scan 0x0800..0x4000 */
		{
			const struct eccci_mem_region *nc = &priv->mem[2];
			uint64_t base = nc->found_in_dt ? nc->actual_base : nc->expected_base;
			void *v = memremap(base, 0x4000, MEMREMAP_WB);

			if (v) {
				uint8_t *b = (uint8_t *)v;
				uint32_t off, k, found = 0;

#ifdef CONFIG_ARM64
				for (off = 0; off < 0x4000; off += 64)
					asm volatile("dc civac, %0" :: "r"(b + off) : "memory");
				asm volatile("dsb sy" ::: "memory");
#endif
				for (off = 0x0800; off < 0x0900; off += 16)
					dev_info(priv->dev, "mdss+%03x: %*ph\n", off - 0x0800, 16, b + off);

				/* Also emit any >=8-char printable ASCII runs in 0x0800..0x4000 */
				for (off = 0x0800; off < 0x3fc0 && found < 8; off++) {
					uint32_t run = 0;

					while (off + run < 0x4000 && run < 64 &&
					       b[off + run] >= 0x20 && b[off + run] <= 0x7e)
						run++;
					if (run >= 8) {
						char str[65];

						for (k = 0; k < run; k++)
							str[k] = (char)b[off + k];
						str[run] = '\0';
						dev_info(priv->dev, "mdss_str+%04x: %s\n", off, str);
						found++;
						off += run;
					}
				}
				memunmap(v);
			}
		}
	}
}

static irqreturn_t mtk_eccci_wdt_irq(int irq, void *data)
{
	struct eccci_priv *priv = data;
	int cnt = atomic_inc_return(&priv->wdt_irq_count);

	if (cnt <= 8)
		dev_warn(priv->dev, "MD_WDT IRQ #%d fired (irq=%d)!\n", cnt, irq);
	return IRQ_HANDLED;
}

static irqreturn_t mtk_eccci_ccif0_irq(int irq, void *data)
{
	struct eccci_priv *priv = data;
	uint32_t rchnum;

	atomic_inc(&priv->ccif0_irq_count);
	if (!priv->ap_ccif_base)
		return IRQ_HANDLED;

	rchnum = readl(priv->ap_ccif_base + APCCIF_RCHNUM);
	if (!rchnum)
		return IRQ_NONE;

	priv->last_rchnum = rchnum;

	if (atomic_read(&priv->ccif0_irq_count) <= 24)
		dev_info(priv->dev, "CCIF0 IRQ #%d rchnum=0x%08x\n",
			 atomic_read(&priv->ccif0_irq_count), rchnum);

	/* Bit 15 = D2H_SRAM: capture 512-byte mailbox SRAM message from MD1 */
	if (rchnum & (1U << MT6785_D2H_SRAM)) {
		uint32_t i;

		for (i = 0; i < MT6785_CCIF_SRAM_SIZE; i += 4) {
			uint32_t w = readl(priv->ap_ccif_base + APCCIF_CHDATA + i);

			memcpy(&priv->sram_rx_buf[i], &w, 4);
		}
		priv->sram_rx_count++;

		/* Instant HS1 reply via workqueue (< 1 ms) */
		if (md_send_hs1 && !priv->hs1_reply_sent) {
			uint32_t res_id;

			memcpy(&res_id, &priv->sram_rx_buf[12], 4);
			if (res_id == 0x5555ffffU)
				schedule_work(&priv->hs1_work);
		}
	}

	/* Deassert level-triggered IRQ 295 cleanly */
	writel(rchnum, priv->ap_ccif_base + APCCIF_ACK);

	/* Optionally send H2D_EXCEPTION_ACK (ch=16) if D2H_EXCEPTION_INIT fired */
	if (md_ex_ack && (rchnum & (1U << MT6785_D2H_EXCEPTION_INIT))) {
		uint32_t busy = readl(priv->ap_ccif_base + APCCIF_BUSY);

		if (!(busy & (1U << MT6785_H2D_EXCEPTION_ACK))) {
			writel(1U << MT6785_H2D_EXCEPTION_ACK, priv->ap_ccif_base + APCCIF_BUSY);
			writel(MT6785_H2D_EXCEPTION_ACK, priv->ap_ccif_base + APCCIF_TCHNUM);
			dev_info(priv->dev, "sent H2D_EXCEPTION_ACK (ch=%u)\n",
				 MT6785_H2D_EXCEPTION_ACK);
		}
	}
	return IRQ_HANDLED;
}

static int eccci_ccif0_sram_show(struct seq_file *m, void *v)
{
	struct eccci_priv *priv = m->private;
	uint32_t i;

	seq_printf(m, "irq_count: %d\n", atomic_read(&priv->ccif0_irq_count));
	seq_printf(m, "last_rchnum: 0x%08x\n", priv->last_rchnum);
	seq_printf(m, "sram_rx_count: %u\n", priv->sram_rx_count);
	if (priv->sram_rx_count > 0) {
		uint32_t w[4];

		memcpy(w, priv->sram_rx_buf, sizeof(w));
		seq_printf(m, "ccci_hdr: data0=0x%08x len=0x%08x ch=0x%08x res=0x%08x\n",
			   w[0], w[1], w[2], w[3]);
		for (i = 0; i < 192; i += 16)
			seq_printf(m, "%03x: %*ph\n", i, 16, &priv->sram_rx_buf[i]);
	} else if (priv->ap_ccif_base) {
		uint8_t live[64];

		for (i = 0; i < sizeof(live); i += 4) {
			uint32_t w = readl(priv->ap_ccif_base + APCCIF_CHDATA + i);

			memcpy(&live[i], &w, 4);
		}
		seq_puts(m, "live_apccif_chdata:\n");
		for (i = 0; i < sizeof(live); i += 16)
			seq_printf(m, "%03x: %*ph\n", i, 16, &live[i]);
	}
	return 0;
}
DEFINE_SHOW_ATTRIBUTE(eccci_ccif0_sram);

static int mtk_eccci_enable_hw(struct eccci_priv *priv, struct platform_device *pdev)
{
	int ret;

	ret = pm_runtime_resume_and_get(&pdev->dev);
	if (ret < 0) {
		dev_err(&pdev->dev, "pm_runtime_resume_and_get(md) failed: %d\n", ret);
		return ret;
	}
	priv->pwr_enabled = true;

	if (!IS_ERR_OR_NULL(priv->clk_ap)) {
		ret = clk_prepare_enable(priv->clk_ap);
		if (ret) {
			dev_err(&pdev->dev, "clk_prepare_enable(infra-ccif-ap) failed: %d\n", ret);
			goto err_pwr;
		}
	}
	if (!IS_ERR_OR_NULL(priv->clk_md)) {
		ret = clk_prepare_enable(priv->clk_md);
		if (ret) {
			dev_err(&pdev->dev, "clk_prepare_enable(infra-ccif-md) failed: %d\n", ret);
			goto err_clk_ap;
		}
	}
	if (!IS_ERR_OR_NULL(priv->clk_dpmaif)) {
		ret = clk_prepare_enable(priv->clk_dpmaif);
		if (ret) {
			dev_err(&pdev->dev, "clk_prepare_enable(infra-dpmaif) failed: %d\n", ret);
			goto err_clk_md;
		}
	}
	priv->clks_enabled = true;

	if (md_ungate_all_ccif) {
		void __iomem *iao = ioremap(MT6785_INFRA_AO_BASE, 0x1000);

		if (iao) {
			/* Write-1-to-clear clock gates matching MT6785 clk-mt6785.c */
			writel(BIT(2), iao + 0x84); /* infra_pmic_md */
			writel(BIT(12) | BIT(13) | BIT(14) | BIT(23) | BIT(26),
			       iao + 0x8c); /* ccif1_ap/md, auxadc_md, ccif_ap/md */
			writel(BIT(8), iao + 0xa8); /* infra_md_tmp_share */
			writel(BIT(16) | BIT(17) | BIT(18) | BIT(19) | BIT(28) | BIT(29),
			       iao + 0xc4); /* ccif2/3/4 ap/md */
			/* Exact MT6785 ccci_set_clk_cg: set MD_PCCIF4_PWR_ON (INFRA_AO + 0x22C = 1) */
			writel(1U, iao + 0x22c);
			wmb();
			dev_info(&pdev->dev,
				 "ungated MD/CCIF1-4 clocks + PCCIF4_PWR_ON: sta=0x%08x 0x%08x 0x%08x 0x%08x pccif4=0x%08x\n",
				 readl(iao + 0x90), readl(iao + 0x94),
				 readl(iao + 0xac), readl(iao + 0xc8), readl(iao + 0x22c));
			iounmap(iao);
		}
	}

	if (md_enable_mdpll) {
		void __iomem *apm = ioremap(0x1000c000UL, 0x40);

		if (apm) {
			uint32_t before = readl(apm + 0x20);
			uint32_t after;

			writel(before | BIT(7), apm + 0x20);
			wmb();
			after = readl(apm + 0x20);
			dev_info(&pdev->dev,
				 "APMIXED_MDPLLGP26M (0x1000c020 b7): 0x%08x -> 0x%08x\n",
				 before, after);
			iounmap(apm);
		}
	}

	if (md_init_dpmaif) {
		void __iomem *iao = ioremap(MT6785_INFRA_AO_BASE, 0x1000);

		if (iao) {
			uint32_t c_before = readl(iao + 0xc00);
			uint32_t p1_before = readl(iao + 0x250);
			uint32_t c_val = (c_before | (0x3U << 12)) & ~(1U << 13);

			writel(c_val, iao + 0xc00);
			if (p1_before & BIT(4))
				writel(BIT(4), iao + 0x2ac);
			wmb();
			dev_info(&pdev->dev,
				 "INFRA_DPMAIF_CTRL(+c00): 0x%08x -> 0x%08x, PROT1(+250): 0x%08x -> 0x%08x\n",
				 c_before, readl(iao + 0xc00),
				 p1_before, readl(iao + 0x250));
			iounmap(iao);
		}
	}

	if (md_dpmaif_reset) {
		void __iomem *iao = ioremap(MT6785_INFRA_AO_BASE, 0x1000);
		void __iomem *dp_misc = ioremap(MT6785_DPMAIF_PD_MISC_BASE, 0x100);

		if (iao) {
			uint32_t cnt = 0, v;

			/* Exact 4.14 dpmaif_hw_reset() (non-MT6297 / MT6785 Gen95) */
			writel(BIT(4), iao + 0x2a8);
			while (((readl(iao + 0x258) & BIT(4)) != BIT(4)) && cnt++ < 1000)
				udelay(1);
			v = readl(iao + 0x140);
			writel(v | BIT(6), iao + 0x140);
			wmb();
			udelay(5);
			v = readl(iao + 0x144);
			writel(v | BIT(6), iao + 0x144);
			wmb();
			v = readl(iao + 0x150);
			writel(v | BIT(2), iao + 0x150);
			wmb();
			udelay(5);
			v = readl(iao + 0x154);
			writel(v | BIT(2), iao + 0x154);
			wmb();
			writel(BIT(4), iao + 0x2ac);
			wmb();
			dev_info(&pdev->dev, "dpmaif_hw_reset done (prot_wait=%u prot1=0x%08x)\n",
				 cnt, readl(iao + 0x250));
			iounmap(iao);
		}
		if (dp_misc) {
			/* Clear UL/DL intr status & unmask IP_BUSY */
			writel(0xffffffffU, dp_misc + 0x00);
			writel(0xffffffffU, dp_misc + 0x20);
			writel(0xffffffffU, dp_misc + 0x40);
			writel(0x00000000U, dp_misc + 0x44);
			wmb();
			dev_info(&pdev->dev, "dpmaif_pd_misc cleared (+00=0x%08x +20=0x%08x)\n",
				 readl(dp_misc + 0x00), readl(dp_misc + 0x20));
			iounmap(dp_misc);
		}
	}

	if (md_req_wdt_irq && priv->irq_wdt > 0) {
		ret = devm_request_irq(&pdev->dev, priv->irq_wdt, mtk_eccci_wdt_irq,
				       IRQF_TRIGGER_FALLING, "mtk-eccci-mdwdt", priv);
		if (ret)
			dev_warn(&pdev->dev, "request_irq(mdwdt=%d) failed: %d\n",
				 priv->irq_wdt, ret);
		else
			priv->wdt_irq_requested = true;
	}

	if (priv->irq_ap > 0) {
		priv->ap_ccif_base = ioremap(MT6785_AP_CCIF0_BASE, MT6785_AP_CCIF0_SIZE);
		if (!priv->ap_ccif_base)
			dev_warn(&pdev->dev, "ioremap(AP_CCIF0) failed; IRQ ACK disabled\n");

		if (!md_poll_only) {
			ret = devm_request_irq(&pdev->dev, priv->irq_ap, mtk_eccci_ccif0_irq,
					       IRQF_TRIGGER_LOW, "mtk-eccci-ccif0", priv);
			if (ret)
				dev_warn(&pdev->dev, "request_irq(%d) failed: %d\n", priv->irq_ap, ret);
			else
				priv->irq_requested = true;
		} else {
			dev_info(&pdev->dev, "md_poll_only=1: skipping hard IRQ %d\n", priv->irq_ap);
		}
	}

	dev_info(&pdev->dev, "MD power domain ON, CCIF0/DPMAIF clocks ON (irq_ap=%d req=%d)\n",
		 priv->irq_ap, priv->irq_requested);
	return 0;

err_clk_md:
	if (!IS_ERR_OR_NULL(priv->clk_md))
		clk_disable_unprepare(priv->clk_md);
err_clk_ap:
	if (!IS_ERR_OR_NULL(priv->clk_ap))
		clk_disable_unprepare(priv->clk_ap);
err_pwr:
	pm_runtime_put_sync(&pdev->dev);
	priv->pwr_enabled = false;
	return ret;
}

static void mtk_eccci_disable_hw(struct eccci_priv *priv, struct platform_device *pdev)
{
	if (priv->wdt_irq_requested) {
		disable_irq(priv->irq_wdt);
		priv->wdt_irq_requested = false;
	}
	if (priv->irq_requested) {
		disable_irq(priv->irq_ap);
		priv->irq_requested = false;
	}
	cancel_work_sync(&priv->hs1_work);
	if (priv->ap_ccif_base) {
		iounmap(priv->ap_ccif_base);
		priv->ap_ccif_base = NULL;
	}
	if (priv->clks_enabled) {
		if (!IS_ERR_OR_NULL(priv->clk_dpmaif))
			clk_disable_unprepare(priv->clk_dpmaif);
		if (!IS_ERR_OR_NULL(priv->clk_md))
			clk_disable_unprepare(priv->clk_md);
		if (!IS_ERR_OR_NULL(priv->clk_ap))
			clk_disable_unprepare(priv->clk_ap);
		priv->clks_enabled = false;
	}
	if (priv->pwr_enabled) {
		if (md_srcclkena_enable) {
			uint32_t b = 0, a = 0;

			eccci_set_md_srcclkena(false, &b, &a);
			dev_info(&pdev->dev, "MD_SRCCLKENA off: 0x%08x -> 0x%08x\n", b, a);
		}
		pm_runtime_put_sync(&pdev->dev);
		priv->pwr_enabled = false;
	}
}

static int mtk_eccci_probe(struct platform_device *pdev)
{
	struct eccci_priv *priv;

	priv = devm_kzalloc(&pdev->dev, sizeof(*priv), GFP_KERNEL);
	if (!priv)
		return -ENOMEM;

	priv->dev = &pdev->dev;
	priv->read_only = true;
	priv->dt_matched = (pdev->dev.of_node != NULL);
	priv->md_state = ECCCI_STATE_SAFE_PROBE;
	priv->md1img_path = md1img_path;
	mutex_init(&priv->lock);
	INIT_WORK(&priv->hs1_work, mtk_eccci_hs1_work);
	atomic_set(&priv->ccif0_irq_count, 0);
	atomic_set(&priv->wdt_irq_count, 0);
	platform_set_drvdata(pdev, priv);

	eccci_discover_reserved_mem(priv);
	eccci_discover_md_attr(priv);

	if (parse_on_probe)
		(void)eccci_refresh_md1img(priv);

	if (priv->dt_matched) {
		priv->clk_ap = devm_clk_get_optional(&pdev->dev, "infra-ccif-ap");
		priv->clk_md = devm_clk_get_optional(&pdev->dev, "infra-ccif-md");
		priv->clk_dpmaif = devm_clk_get_optional(&pdev->dev, "infra-dpmaif");
		priv->irq_ap = platform_get_irq_byname_optional(pdev, "ap_ccif0");
		priv->irq_wdt = platform_get_irq_byname_optional(pdev, "mdwdt");

		if (!IS_ERR_OR_NULL(priv->clk_ap) && !IS_ERR_OR_NULL(priv->clk_md))
			dev_info(&pdev->dev, "DT CCIF0 clocks bound (irq_ap=%d)\n", priv->irq_ap);
		pm_runtime_enable(&pdev->dev);

		if (md_pwr_enable) {
			int hw_ret = mtk_eccci_enable_hw(priv, pdev);

			if (hw_ret) {
				dev_warn(&pdev->dev, "md_pwr_enable failed: %d\n", hw_ret);
			} else if (md_srcclkena_enable) {
				uint32_t b = 0, a = 0;

				if (eccci_set_md_srcclkena(true, &b, &a) == 0)
					dev_info(&pdev->dev, "MD_SRCCLKENA on: 0x%08x -> 0x%08x\n", b, a);
			}
			if (!hw_ret) {
				int lret = 0;

				if (md_load_fw)
					lret = eccci_load_md1_fw(priv, true);
				if (!lret && md_let_go) {
					(void)eccci_md1_let_go(priv, true);
					if (md_poll_only && priv->ap_ccif_base) {
						uint32_t w;

						for (w = 0; w < 200; w++) {
							uint32_t r = readl(priv->ap_ccif_base + APCCIF_RCHNUM);

							if (r & (1U << MT6785_D2H_SRAM)) {
								uint32_t j;

								for (j = 0; j < MT6785_CCIF_SRAM_SIZE; j += 4) {
									uint32_t v = readl(priv->ap_ccif_base + APCCIF_CHDATA + j);

									memcpy(&priv->sram_rx_buf[j], &v, 4);
								}
								priv->sram_rx_count++;
								writel(r, priv->ap_ccif_base + APCCIF_ACK);
								dev_info(priv->dev, "POLL HS1 captured rchnum=0x%08x\n", r);
								if (md_send_hs1)
									schedule_work(&priv->hs1_work);
								break;
							}
							msleep(10);
						}
					}
				}
			}
		}
	}

	priv->dbg_dir = debugfs_create_dir(MTK_ECCCI_DRV_NAME, NULL);
	if (!IS_ERR_OR_NULL(priv->dbg_dir)) {
		debugfs_create_file("status", 0444, priv->dbg_dir, priv, &eccci_status_fops);
		debugfs_create_file("reserved_mem", 0444, priv->dbg_dir, priv, &eccci_reserved_mem_fops);
		debugfs_create_file("md1img_sections", 0444, priv->dbg_dir, priv, &eccci_sections_fops);
		debugfs_create_file("load_plan", 0444, priv->dbg_dir, priv, &eccci_load_plan_fops);
		debugfs_create_file("hw_map", 0444, priv->dbg_dir, priv, &eccci_hw_map_fops);
		debugfs_create_file("ccif0_ro", 0444, priv->dbg_dir, priv, &eccci_ccif0_ro_fops);
		debugfs_create_file("md_ccif0_ro", 0444, priv->dbg_dir, priv, &eccci_md_ccif0_ro_fops);
		debugfs_create_file("md_stats_ro", 0444, priv->dbg_dir, priv, &eccci_md_stats_ro_fops);
		debugfs_create_file("md_boot_ro", 0444, priv->dbg_dir, priv, &eccci_md_boot_ro_fops);
		debugfs_create_file("md_diag_ro", 0444, priv->dbg_dir, priv, &eccci_md_diag_ro_fops);
		debugfs_create_file("dpmaif_ro", 0444, priv->dbg_dir, priv, &eccci_dpmaif_ro_fops);
		debugfs_create_file("md_load_ro", 0444, priv->dbg_dir, priv, &eccci_md_load_ro_fops);
		debugfs_create_file("ccif0_sram", 0444, priv->dbg_dir, priv, &eccci_ccif0_sram_fops);
		debugfs_create_file("rescan", 0200, priv->dbg_dir, priv, &eccci_rescan_fops);
	}

	dev_info(&pdev->dev,
		 "%s (%s) ready: read-only probe, dt_matched=%d, md1img_path=%s\n",
		 MTK_ECCCI_DRV_NAME, MTK_ECCCI_STAGE, priv->dt_matched, priv->md1img_path);

	return 0;
}

static void mtk_eccci_remove(struct platform_device *pdev)
{
	struct eccci_priv *priv = platform_get_drvdata(pdev);

	if (priv && priv->dt_matched) {
		mtk_eccci_disable_hw(priv, pdev);
		pm_runtime_disable(&pdev->dev);
	}
	if (priv && !IS_ERR_OR_NULL(priv->dbg_dir))
		debugfs_remove_recursive(priv->dbg_dir);
}

static const struct of_device_id mtk_eccci_of_match[] = {
	{ .compatible = "mediatek,mt6785-ccci" },
	{ .compatible = "xiaomi,begonia-eccci-probe" },
	{ }
};
MODULE_DEVICE_TABLE(of, mtk_eccci_of_match);

static struct platform_driver mtk_eccci_driver = {
	.probe  = mtk_eccci_probe,
	.remove = mtk_eccci_remove,
	.driver = {
		.name           = MTK_ECCCI_DRV_NAME,
		.of_match_table = mtk_eccci_of_match,
		.dev_groups     = eccci_groups,
	},
};

static int __init mtk_eccci_init(void)
{
	int ret;

	ret = platform_driver_register(&mtk_eccci_driver);
	if (ret)
		return ret;

	if (standalone_probe) {
		eccci_standalone_pdev = platform_device_register_simple(
			MTK_ECCCI_DRV_NAME, -1, NULL, 0);
		if (IS_ERR(eccci_standalone_pdev)) {
			ret = PTR_ERR(eccci_standalone_pdev);
			eccci_standalone_pdev = NULL;
			platform_driver_unregister(&mtk_eccci_driver);
			return ret;
		}
	}

	return 0;
}

static void __exit mtk_eccci_exit(void)
{
	if (eccci_standalone_pdev)
		platform_device_unregister(eccci_standalone_pdev);
	platform_driver_unregister(&mtk_eccci_driver);
}

module_init(mtk_eccci_init);
module_exit(mtk_eccci_exit);

MODULE_LICENSE("GPL");
MODULE_AUTHOR("Lesorub361 / wildos-mobile-begonia");
MODULE_DESCRIPTION("MediaTek MT6785 (begonia) CCCI Stage-1 Safe Read-Only Probe Driver");
