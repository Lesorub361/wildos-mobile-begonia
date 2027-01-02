/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * MediaTek MT6785 (begonia) Mainline CCCI Stage-1 Safe Probe Header
 *
 * Stage 1 scope:
 *   - Read-only discovery of /reserved-memory/mblock-{18..21}* nodes
 *   - Read-only, bounds-checked parsing of MTK_IMG_HDR sections in md1img
 *   - Export status & section table via debugfs and sysfs
 *
 * Safety invariants (MUST remain true in Stage 1):
 *   - NEVER open md1img or any block device for writing
 *   - NEVER touch nvram, nvdata, nvcfg, protect1, or protect2
 *   - NEVER disable or cycle vmodem, vsram_md, vaud18, vrf18, vbif28, vapu
 *   - NEVER write to reserved modem RAM (mblock-18..21)
 */

#ifndef _MTK_ECCCI_H
#define _MTK_ECCCI_H

#ifdef __KERNEL__
#include <linux/types.h>
#include <linux/mutex.h>
#include <linux/device.h>
#include <linux/dcache.h>
#include <linux/atomic.h>
#include <linux/workqueue.h>
#else
#include <stdint.h>
#include <stdbool.h>
#endif

#define MTK_ECCCI_DRV_NAME		"mtk_eccci"
#define MTK_ECCCI_STAGE			"stage50-lte-aud"

/* Standard MediaTek MTK_IMG_HDR constants */
#define MTK_IMG_HDR_MAGIC		0x58881688U
#define MTK_IMG_HDR_EXT_MAGIC		0x58891689U
#define MTK_IMG_HDR_SIZE		512U
#define MTK_IMG_HDR_NAME_LEN		32U
#define MTK_IMG_DEFAULT_ALIGN		16U

/* Upper bounds to prevent runaway loops or huge allocations */
#define ECCCI_MAX_SECTIONS		64U
#define ECCCI_MAX_MD1IMG_BYTES		(256ULL * 1024ULL * 1024ULL)

/* MT6785 (begonia) reserved-memory nodes (docs/modem-map.md) */
#define ECCCI_NUM_MEM_REGIONS		4

struct mtk_img_hdr {
	uint32_t magic;
	uint32_t dsize;
	char     name[MTK_IMG_HDR_NAME_LEN];
	uint32_t maddr;
	uint32_t mode;
	uint32_t ext_magic;
	uint32_t hdr_size;
	uint32_t hdr_version;
	uint32_t img_type;
	uint32_t img_list_end;
	uint32_t align_size;
	uint32_t dsize_extend;
	uint32_t maddr_extend;
	uint8_t  reserved[432];
} __attribute__((packed));

#define ECCCI_STATIC_ASSERT(cond, msg) _Static_assert(cond, msg)
ECCCI_STATIC_ASSERT(sizeof(struct mtk_img_hdr) == MTK_IMG_HDR_SIZE,
		    "struct mtk_img_hdr must be exactly 512 bytes");

struct eccci_md_section {
	uint64_t offset;
	uint64_t data_offset;
	uint64_t size;
	uint64_t maddr;
	uint32_t img_type;
	uint32_t ext_magic;
	uint32_t align_size;
	bool     is_cert;
	bool     is_last;
	char     name[MTK_IMG_HDR_NAME_LEN + 1];
};

struct eccci_md_image_info {
	uint64_t total_size;
	uint32_t num_sections;
	bool     truncated;
	struct eccci_md_section sections[ECCCI_MAX_SECTIONS];
};

/* Pure header parser helper (shared with userspace test tool) */
int eccci_parse_single_hdr(const uint8_t *raw, size_t len, uint64_t offset,
			   uint64_t file_size, struct eccci_md_section *out,
			   uint64_t *next_offset);

#ifdef __KERNEL__

enum eccci_md_state {
	ECCCI_STATE_SAFE_PROBE = 0,
	ECCCI_STATE_PARSED,
	ECCCI_STATE_NO_IMAGE,
	ECCCI_STATE_ERROR,
};

struct eccci_mem_region {
	const char *dt_name;
	uint64_t    expected_base;
	uint64_t    expected_size;
	uint64_t    actual_base;
	uint64_t    actual_size;
	bool        found_in_dt;
	bool        matches_map;
};

struct platform_device;

struct eccci_priv {
	struct device             *dev;
	struct platform_device    *pdev;
	struct mutex               lock;
	struct dentry             *dbg_dir;
	struct delayed_work        boot_work;
	enum eccci_md_state        md_state;
	bool                       read_only;
	bool                       dt_matched;
	const char                *md1img_path;
	int                        last_parse_err;
	bool                       has_md_attr_node;
	uint32_t                   md_drdi_rf_set_idx;
	uint32_t                   md_product_model_id;
	struct clk                *clk_ap;
	struct clk                *clk_md;
	struct clk                *clk_dpmaif;
	int                        irq_ap;
	int                        irq_wdt;
	int                        irq_dpmaif;
	bool                       pwr_enabled;
	bool                       clks_enabled;
	bool                       irq_requested;
	bool                       wdt_irq_requested;
	atomic_t                   ccif0_irq_count;
	atomic_t                   wdt_irq_count;
	bool                       fw_loaded;
	uint32_t                   fw_sections_loaded;
	uint64_t                   fw_bytes_loaded;
	uint32_t                   fw_first_word0;
	uint32_t                   fw_first_word1;
	bool                       md_boot_triggered;
	uint32_t                   md_boot_stats_before;
	uint32_t                   md_boot_stats_after;
	void __iomem              *ap_ccif_base;
	uint32_t                   last_rchnum;
	uint32_t                   sram_rx_count;
	bool                       hs1_reply_sent;
	struct work_struct         hs1_work;
	uint8_t                    sram_rx_buf[512];
	void                      *smem_va;
	uint32_t                   smem_size;
	struct eccci_ccism        *ccism;
	struct eccci_dpmaif       *dpmaif;
	struct eccci_mem_region    mem[ECCCI_NUM_MEM_REGIONS];
	struct eccci_md_image_info img;
};

const char *eccci_state_name(enum eccci_md_state state);
int eccci_parse_md1img_file(const char *path, struct eccci_md_image_info *info,
			    struct device *dev);
struct seq_file;
int eccci_hw_map_show(struct seq_file *m, void *v);
int eccci_dump_ccif0_ro(struct seq_file *m, bool allow_ioremap);
int eccci_dump_md_ccif0_ro(struct seq_file *m, bool allow_ioremap);
int eccci_dump_md_stats_ro(struct seq_file *m, bool allow_ioremap);
int eccci_set_md_srcclkena(bool enable, uint32_t *before_out, uint32_t *after_out);
int eccci_dump_md_boot_ro(struct seq_file *m, bool allow_ioremap);
int eccci_dump_md_diag_ro(struct seq_file *m, bool allow_ioremap);
int eccci_dump_dpmaif_ro(struct seq_file *m, bool allow_ioremap);
int eccci_load_md1_fw(struct eccci_priv *priv, bool do_load);
int eccci_md1_let_go(struct eccci_priv *priv, bool do_boot);
int eccci_send_hs1_runtime_data(struct eccci_priv *priv);
int eccci_dump_md_load_ro(struct seq_file *m, struct eccci_priv *priv);
void *eccci_smem_map_wc(uint64_t phys_base, uint32_t size);
void eccci_smem_unmap_wc(void *va);
int eccci_ccism_init(struct eccci_priv *priv);
void eccci_ccism_exit(struct eccci_priv *priv);
void eccci_ccism_on_irq(struct eccci_priv *priv, uint32_t rchnum);
int eccci_ccism_dump_ro(struct seq_file *m, struct eccci_priv *priv);
int eccci_dpmaif_init(struct eccci_priv *priv);
void eccci_dpmaif_exit(struct eccci_priv *priv);
int eccci_dpmaif_dump_ro(struct seq_file *m, struct eccci_priv *priv);
int eccci_dpmaif_set_if_id(struct eccci_priv *priv, uint8_t if_id);
uint8_t eccci_dpmaif_get_if_id(struct eccci_priv *priv);

#endif /* __KERNEL__ */

#endif /* _MTK_ECCCI_H */
