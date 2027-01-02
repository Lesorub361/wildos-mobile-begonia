// SPDX-License-Identifier: GPL-2.0-only
/*
 * MediaTek MT6785 (begonia, Gen95) CCISM Shared-Memory Ring Engine:
 *   - Q0: CCCI_CONTROL (HS3 READY, MD_EX), CCCI_SYSTEM, CCCI_STATUS (heartbeat)
 *   - Q1: CCCI_RPC in-kernel responder (Begonia GPIO/EINT/CLKBUF/DTSI/TRNG)
 *   - Q4: CCCI_FS packet-framed misc device (/dev/ccci_fs0) for userspace ccci_fsd
 *   - Q5: CCCI_UART2 (ttyC0 AT / GSM 07.10 MUX) byte-stream misc device (/dev/ccci_at0)
 *   - Q2/Q3/Q6/Q8: drain & log so MD1 rings never stall
 */

#include <linux/atomic.h>
#include <linux/delay.h>
#include <linux/device.h>
#include <linux/fs.h>
#include <linux/ioctl.h>
#include <linux/io.h>
#include <linux/kfifo.h>
#include <linux/miscdevice.h>
#include <linux/mm.h>
#include <linux/moduleparam.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/poll.h>
#include <linux/random.h>
#include <linux/seq_file.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/uaccess.h>
#include <linux/vmalloc.h>
#include <linux/wait.h>
#include <linux/workqueue.h>

#include "mt6785_modem_hw.h"
#include "mtk_eccci.h"

/* CCISM ring buffer constants matching MT6785 Gen95 ccci_ringbuf.c / ccci_hif_ccif.c */
#define CCISM_SMEM_OFF_MCU		0x00028000U
#define CCISM_SMEM_SIZE_MCU		0x000B4400U
#define CCISM_QUEUE_NUM			16U
#define CCISM_RB_CTL_LEN		40U
#define CCISM_RB_HDR_SIZE		8U
#define CCISM_RB_CTL_SIZE		24U
#define CCISM_RB_HDR_MAGIC		0xEE0000EEU
#define CCISM_RB_FTR_MAGIC		0xFF0000FFU
#define CCISM_PKT_HDR_MAGIC		0xAABBAABBU
#define CCISM_PKT_FTR_MAGIC		0xCCDDEEFFU
#define CCISM_PKT_HDR_LEN		8U
#define CCISM_PKT_FTR_LEN		8U

/* CCCI logical channels (begonia-q-oss ccci_core.h) */
#define CCCI_CH_CONTROL_RX		0U
#define CCCI_CH_CONTROL_TX		1U
#define CCCI_CH_SYSTEM_RX		2U
#define CCCI_CH_SYSTEM_TX		3U
#define CCCI_CH_PCM_RX			4U
#define CCCI_CH_PCM_TX			5U
#define CCCI_CH_UART2_RX		10U
#define CCCI_CH_UART2_TX		12U
#define CCCI_CH_FS_RX			14U
#define CCCI_CH_FS_TX			15U
#define CCCI_CH_RPC_RX			32U
#define CCCI_CH_RPC_TX			33U
#define CCCI_CH_STATUS_RX		67U
#define CCCI_CH_STATUS_TX		68U

/* RAW_AUDIO NC SMEM window (matches ccci_md_load.c AUDIO_RAW_SHARE_MEMORY) */
#define CCISM_SMEM_OFF_AUDIO		0x0001B000U
#define CCISM_SMEM_SIZE_AUDIO		0x0000D000U

/* Standard CCCI audio ioctls */
#define CCCI_IOC_MAGIC			'C'
#define CCCI_IOC_GET_MD_STATE		_IOR(CCCI_IOC_MAGIC, 1, unsigned int)
#define CCCI_IOC_GET_RAW_AUD_SIZE	_IOR(CCCI_IOC_MAGIC, 100, unsigned int)

#define CCCI_HDR_SIZE			16U
#define CCCI_HDR_CH_MASK		0x0000FFFFU
#define CCCI_HDR_SEQ_SHIFT		16U
#define CCCI_HDR_SEQ_MASK		0x7FFF0000U
#define CCCI_HDR_ASSERT_BIT		0x80000000U

#define CCCI_MSG_MD_NORMAL_BOOT		0x0U
#define CCCI_MSG_MD_EX			0x4U
#define CCCI_MSG_MD_EX_REC_OK		0x6U
#define CCCI_MSG_MD_EX_PASS		0x8U
#define CCCI_CHK_ID_HS1			0x5555FFFFU

/* CCCI RPC opcodes (begonia-q-oss port_rpc.h) */
#define RPC_API_RESP_ID			0xFFFF0000U
#define RPC_OP_GET_TDD_EINT_NUM		0x4001U
#define RPC_OP_GET_GPIO_NUM		0x4002U
#define RPC_OP_GET_ADC_NUM		0x4003U
#define RPC_OP_GET_EMI_CLK_TYPE		0x4004U
#define RPC_OP_GET_EINT_ATTR		0x4005U
#define RPC_OP_GET_GPIO_VAL		0x4006U
#define RPC_OP_GET_ADC_VAL		0x4007U
#define RPC_OP_GET_RF_CLK_BUF		0x4008U
#define RPC_OP_GET_GPIO_ADC		0x4009U
#define RPC_OP_USIM2NFC			0x400AU
#define RPC_OP_DSP_EMI_MPU		0x400BU
#define RPC_OP_CCCI_LHIF_MAP		0x400DU
#define RPC_OP_DTSI_QUERY		0x400EU
#define RPC_OP_QUERY_AP_SYS_PROP	0x400FU
#define RPC_OP_SAR_TABLE_IDX		0x4010U
#define RPC_OP_TRNG			0x4012U
#define RPC_OP_QUERY_CARD_TYPE		0x4013U
#define RPC_OP_IT			0x4321U

#define RPC_FS_PARAM_ERROR		(-2)
#define RPC_FS_FUNC_FAIL		(-5)
#define ERR_SIM_EINT_QUERY_TYPE		(-12)
#define ERR_SIM_EINT_QUERY_STRING	(-11)

/* MT6785 GPIO DIN base (0x10005000 + 0x200) */
#define MT6785_GPIO_BASE		0x10005000UL
#define MT6785_GPIO_DIN_OFF		0x200U

/* Userspace FS packet ring & AT byte FIFO */
#define FS_PKT_SLOTS			64U
#define FS_PKT_MAX_LEN			4096U
#define AT_RX_FIFO_SIZE			65536U
#define AT_MAX_TX_CHUNK			3456U
#define CCISM_WORK_BUF_SIZE		4096U

struct ccism_q_geom {
	uint32_t off;
	uint32_t rx_sz;
	uint32_t tx_sz;
	uint32_t span;
};

struct fs_pkt_slot {
	uint32_t len;
	uint8_t data[FS_PKT_MAX_LEN];
};

struct eccci_ccism {
	struct eccci_priv *priv;
	struct ccism_q_geom qg[CCISM_QUEUE_NUM];
	struct workqueue_struct *wq;
	struct work_struct rx_work;
	atomic_t pending_qmask;
	bool stopping;

	struct mutex ccif_tx_lock;
	struct mutex q0_send_lock;
	struct mutex q_tx_lock[CCISM_QUEUE_NUM];
	void __iomem *gpio_base;

	/* Protocol state & stats */
	bool hs3_ready;
	uint32_t hs3_boot_id;
	uint16_t rpc_tx_seq;
	uint16_t fs_tx_seq;
	uint16_t at_tx_seq;
	uint16_t q0_tx_seq;
	uint32_t rpc_rx_cnt;
	uint32_t rpc_tx_cnt;
	uint32_t fs_rx_cnt;
	uint32_t fs_tx_cnt;
	uint32_t fs_drop_cnt;
	uint32_t at_rx_cnt;
	uint32_t at_tx_cnt;
	uint32_t at_drop_cnt;
	uint32_t sys_rx_cnt;
	uint32_t status_rx_cnt;
	uint32_t ex_rx_cnt;
	uint32_t aud_rx_cnt;
	uint32_t aud_tx_cnt;
	uint32_t aud_drop_cnt;
	uint32_t other_rx_cnt;

	/* /dev/ccci_fs0 packet ring */
	struct miscdevice fs_misc;
	bool fs_misc_reg;
	struct mutex fs_rx_lock;
	wait_queue_head_t fs_wait;
	uint32_t fs_head;
	uint32_t fs_tail;
	uint32_t fs_count;
	struct fs_pkt_slot *fs_slots;

	/* /dev/ccci_aud (Q0 ch 4/5 speech control) & /dev/ccci_raw_audio (SMEM mmap) */
	struct miscdevice aud_misc;
	bool aud_misc_reg;
	struct mutex aud_rx_lock;
	wait_queue_head_t aud_wait;
	uint32_t aud_head;
	uint32_t aud_tail;
	uint32_t aud_count;
	struct fs_pkt_slot *aud_slots;

	struct miscdevice raw_aud_misc;
	bool raw_aud_misc_reg;
	uint64_t raw_aud_phy;
	uint32_t raw_aud_size;

	/* /dev/ccci_at0 byte stream */
	struct miscdevice at_misc;
	bool at_misc_reg;
	spinlock_t at_rx_lock;
	wait_queue_head_t at_wait;
	DECLARE_KFIFO(at_rx_fifo, uint8_t, AT_RX_FIFO_SIZE);

	/* Scratch work buffers (single ordered workqueue) */
	uint8_t *rx_buf;
	uint8_t *tx_buf;
};

static const uint32_t mt6785_rx_q[CCISM_QUEUE_NUM] = {
	80 * 1024, 80 * 1024, 40 * 1024, 80 * 1024,
	20 * 1024, 20 * 1024, 64 * 1024, 0,
	8 * 1024, 0, 0, 0, 0, 0, 0, 0
};

static const uint32_t mt6785_tx_q[CCISM_QUEUE_NUM] = {
	128 * 1024, 40 * 1024, 8 * 1024, 40 * 1024,
	20 * 1024, 20 * 1024, 64 * 1024, 0,
	8 * 1024, 0, 0, 0, 0, 0, 0, 0
};

static char *md_product_name = "begonia";
module_param(md_product_name, charp, 0644);
MODULE_PARM_DESC(md_product_name, "Value returned for RPC QUERY_AP_SYS_PROP ro.product.name (default: begonia)");

/* Little-endian helpers (portable across Linux 6.8..7.4 without unaligned header churn) */
static inline uint32_t rd_le32(const void *p, size_t off)
{
	__le32 v;

	memcpy(&v, (const uint8_t *)p + off, 4);
	return le32_to_cpu(v);
}

static inline void wr_le32(void *p, size_t off, uint32_t val)
{
	__le32 v = cpu_to_le32(val);

	memcpy((uint8_t *)p + off, &v, 4);
}

static inline void write_ccci_hdr(void *dst, uint32_t d0, uint32_t d1,
				  uint16_t ch, uint16_t seq, bool assert_bit,
				  uint32_t res)
{
	uint32_t w2 = ((uint32_t)ch & CCCI_HDR_CH_MASK) |
		      (((uint32_t)seq << CCCI_HDR_SEQ_SHIFT) & CCCI_HDR_SEQ_MASK) |
		      (assert_bit ? CCCI_HDR_ASSERT_BIT : 0U);

	wr_le32(dst, 0x00, d0);
	wr_le32(dst, 0x04, d1);
	wr_le32(dst, 0x08, w2);
	wr_le32(dst, 0x0c, res);
}

/* ---- Write-combined SMEM mapping shared with ccci_md_load.c ---- */

void *eccci_smem_map_wc(uint64_t phys_base, uint32_t size)
{
	unsigned long pfn = (unsigned long)(phys_base >> PAGE_SHIFT);
	unsigned int nr_pages = PAGE_ALIGN(size) >> PAGE_SHIFT;
	struct page **pages;
	void *va = NULL;
	unsigned int i;

	pages = kvmalloc_array(nr_pages, sizeof(*pages), GFP_KERNEL);
	if (pages) {
		for (i = 0; i < nr_pages; i++)
			pages[i] = pfn_to_page(pfn + i);
		if (pfn_valid(pfn)) {
			uint8_t *lin = phys_to_virt(phys_base);
#ifdef CONFIG_ARM64
			uint32_t off;

			for (off = 0; off < size; off += 64)
				asm volatile("dc civac, %0" :: "r"(lin + off) : "memory");
			asm volatile("dsb sy" ::: "memory");
#else
			(void)lin;
#endif
		}
		va = vmap(pages, nr_pages, VM_MAP, pgprot_writecombine(PAGE_KERNEL));
		kvfree(pages);
	}
	if (!va)
		va = memremap(phys_base, size, MEMREMAP_WB);
	return va;
}

void eccci_smem_unmap_wc(void *va)
{
	if (!va)
		return;
	if (is_vmalloc_addr(va))
		vunmap(va);
	else
		memunmap(va);
}

/* ---- CCISM Ring Buffer RX/TX ---- */

static void rb_copy_wrap(const uint8_t *ring, uint32_t rlen, uint32_t pos,
			 void *dst, uint32_t cnt)
{
	uint32_t first;

	if (!cnt)
		return;
	pos %= rlen;
	first = rlen - pos;
	if (cnt <= first) {
		memcpy(dst, ring + pos, cnt);
	} else {
		memcpy(dst, ring + pos, first);
		memcpy((uint8_t *)dst + first, ring, cnt - first);
	}
}

static void rb_write_wrap(uint8_t *ring, uint32_t rlen, uint32_t pos,
			  const void *src, uint32_t cnt)
{
	uint32_t first;

	if (!cnt)
		return;
	pos %= rlen;
	first = rlen - pos;
	if (cnt <= first) {
		memcpy(ring + pos, src, cnt);
	} else {
		memcpy(ring + pos, src, first);
		memcpy(ring, (const uint8_t *)src + first, cnt - first);
	}
}

static void rb_zero_wrap(uint8_t *ring, uint32_t rlen, uint32_t pos, uint32_t cnt)
{
	uint32_t first;

	if (!cnt)
		return;
	pos %= rlen;
	first = rlen - pos;
	if (cnt <= first) {
		memset(ring + pos, 0, cnt);
	} else {
		memset(ring + pos, 0, first);
		memset(ring, 0, cnt - first);
	}
}

static uint8_t *ccism_q_base(struct eccci_ccism *c, uint32_t q)
{
	if (!c || !c->priv || !c->priv->smem_va || q >= CCISM_QUEUE_NUM)
		return NULL;
	return (uint8_t *)c->priv->smem_va + CCISM_SMEM_OFF_MCU + c->qg[q].off;
}

static int ccism_ring_dequeue_rx(struct eccci_ccism *c, uint32_t q,
				 void *pkt_out, size_t pkt_cap, size_t *pkt_len_out)
{
	uint8_t *buf = ccism_q_base(c, q);
	uint8_t *rx_buf;
	uint8_t hdr_raw[CCISM_PKT_HDR_LEN], ftr_raw[CCISM_PKT_FTR_LEN];
	uint32_t rx_r, rx_w, rx_len, avail, hdr_magic, pkt_len, padded_len;
	uint32_t payload_pos, ftr_pos, next_r;

	if (!buf || !pkt_out || !pkt_len_out)
		return -EINVAL;
	*pkt_len_out = 0;

	rmb();
	if (rd_le32(buf, 0x00) != CCISM_RB_HDR_MAGIC ||
	    rd_le32(buf, 0x04) != CCISM_RB_HDR_MAGIC)
		return -EBADMSG;

	rx_r = rd_le32(buf, 0x08);
	rx_w = rd_le32(buf, 0x0c);
	rx_len = rd_le32(buf, 0x10);
	if (rx_len < 32 || rx_r >= rx_len || rx_w >= rx_len)
		return -EBADMSG;

	avail = (rx_w >= rx_r) ? (rx_w - rx_r) : (rx_len - rx_r + rx_w);
	if (!avail)
		return -EAGAIN;
	if (avail < CCISM_PKT_HDR_LEN)
		return -EPROTO;

	rx_buf = buf + CCISM_RB_HDR_SIZE + CCISM_RB_CTL_SIZE;
	rb_copy_wrap(rx_buf, rx_len, rx_r, hdr_raw, sizeof(hdr_raw));
	hdr_magic = rd_le32(hdr_raw, 0);
	pkt_len = rd_le32(hdr_raw, 4);
	if (hdr_magic != CCISM_PKT_HDR_MAGIC)
		return -EBADMSG;
	if (pkt_len < CCCI_HDR_SIZE || pkt_len > rx_len - 16U)
		return -EBADMSG;

	padded_len = (pkt_len + CCISM_PKT_HDR_LEN + CCISM_PKT_FTR_LEN + 7U) & ~7U;
	if (padded_len > avail || padded_len >= rx_len)
		return -EPROTO;

	ftr_pos = (rx_r + padded_len - CCISM_PKT_FTR_LEN) % rx_len;
	rb_copy_wrap(rx_buf, rx_len, ftr_pos, ftr_raw, sizeof(ftr_raw));
	if (rd_le32(ftr_raw, 0) != CCISM_PKT_FTR_MAGIC ||
	    rd_le32(ftr_raw, 4) != CCISM_PKT_FTR_MAGIC)
		return -EBADMSG;

	next_r = (rx_r + padded_len) % rx_len;
	if (pkt_len > pkt_cap) {
		/* Advance past oversized packet so ring does not wedge */
		mb();
		wr_le32(buf, 0x08, next_r);
		mb();
		*pkt_len_out = pkt_len;
		return -ENOSPC;
	}

	payload_pos = (rx_r + CCISM_PKT_HDR_LEN) % rx_len;
	rb_copy_wrap(rx_buf, rx_len, payload_pos, pkt_out, pkt_len);
	*pkt_len_out = pkt_len;

	mb();
	wr_le32(buf, 0x08, next_r);
	(void)READ_ONCE(*(const uint32_t *)(buf + 0x08));
	mb();
	return 0;
}

static int ccism_ccif_kick(struct eccci_ccism *c, uint32_t q)
{
	struct eccci_priv *priv = c->priv;
	uint32_t busy, tries;

	if (!priv->ap_ccif_base || q >= 16U)
		return -ENODEV;

	mutex_lock(&c->ccif_tx_lock);
	for (tries = 0; tries < 200; tries++) {
		busy = readl(priv->ap_ccif_base + APCCIF_BUSY);
		if (!(busy & BIT(q)))
			break;
		udelay(50);
	}
	if (busy & BIT(q)) {
		/*
		 * Matching stock md_ccif_send(): channel already latched for MD;
		 * packet is already visible in TX ring so MD will drain it.
		 */
		mutex_unlock(&c->ccif_tx_lock);
		return 0;
	}
	writel(BIT(q), priv->ap_ccif_base + APCCIF_BUSY);
	wmb();
	writel(q, priv->ap_ccif_base + APCCIF_TCHNUM);
	wmb();
	mutex_unlock(&c->ccif_tx_lock);
	return 0;
}

static int ccism_ring_send_tx(struct eccci_ccism *c, uint32_t q,
			      const void *pkt, size_t pkt_len)
{
	uint8_t *buf = ccism_q_base(c, q);
	uint8_t *tx_buf;
	uint8_t hdr_raw[CCISM_PKT_HDR_LEN], ftr_raw[CCISM_PKT_FTR_LEN];
	uint32_t rx_len, tx_r, tx_w, tx_len, aligned_len, need, avail, w;

	if (!buf || !pkt || pkt_len < CCCI_HDR_SIZE)
		return -EINVAL;

	mutex_lock(&c->q_tx_lock[q]);
	rmb();
	if (rd_le32(buf, 0x00) != CCISM_RB_HDR_MAGIC ||
	    rd_le32(buf, 0x04) != CCISM_RB_HDR_MAGIC) {
		mutex_unlock(&c->q_tx_lock[q]);
		return -EBADMSG;
	}

	rx_len = rd_le32(buf, 0x10);
	tx_r = rd_le32(buf, 0x14);
	tx_w = rd_le32(buf, 0x18);
	tx_len = rd_le32(buf, 0x1c);
	if (tx_len < 32 || tx_r >= tx_len || tx_w >= tx_len ||
	    pkt_len > tx_len - 16U) {
		mutex_unlock(&c->q_tx_lock[q]);
		return -EBADMSG;
	}

	aligned_len = ((uint32_t)pkt_len + 7U) & ~7U;
	need = CCISM_PKT_HDR_LEN + aligned_len + CCISM_PKT_FTR_LEN;
	if (tx_r == tx_w)
		avail = tx_len - 1U;
	else if (tx_r < tx_w)
		avail = tx_len - tx_w - 1U + tx_r;
	else
		avail = tx_r - tx_w - 1U;

	if (need >= avail) {
		mutex_unlock(&c->q_tx_lock[q]);
		return -ENOSPC;
	}

	tx_buf = buf + CCISM_RB_HDR_SIZE + CCISM_RB_CTL_SIZE + rx_len;
	wr_le32(hdr_raw, 0, CCISM_PKT_HDR_MAGIC);
	wr_le32(hdr_raw, 4, (uint32_t)pkt_len);
	wr_le32(ftr_raw, 0, CCISM_PKT_FTR_MAGIC);
	wr_le32(ftr_raw, 4, CCISM_PKT_FTR_MAGIC);

	w = tx_w;
	rb_write_wrap(tx_buf, tx_len, w, hdr_raw, sizeof(hdr_raw));
	w = (w + CCISM_PKT_HDR_LEN) % tx_len;
	rb_write_wrap(tx_buf, tx_len, w, pkt, (uint32_t)pkt_len);
	if (aligned_len > (uint32_t)pkt_len)
		rb_zero_wrap(tx_buf, tx_len, (w + (uint32_t)pkt_len) % tx_len,
			     aligned_len - (uint32_t)pkt_len);
	w = (w + aligned_len) % tx_len;
	rb_write_wrap(tx_buf, tx_len, w, ftr_raw, sizeof(ftr_raw));
	w = (w + CCISM_PKT_FTR_LEN) % tx_len;

	/* WC drain & readback barrier matching omnipha mtk-ccci-hs.c */
	wmb();
	(void)READ_ONCE(*(const uint8_t *)(tx_buf + ((w + tx_len - CCISM_PKT_FTR_LEN) % tx_len)));
	mb();
	wr_le32(buf, 0x18, w);
	wmb();
	(void)READ_ONCE(*(const uint32_t *)(buf + 0x18));
	mb();
	mutex_unlock(&c->q_tx_lock[q]);

	return ccism_ccif_kick(c, q);
}

/* ---- Begonia MT6785 Hardware Lookup Tables (from stock dtbo) ---- */

static int begonia_lookup_gpio(const char *name, size_t len, uint32_t *gpio_out)
{
	static const struct {
		const char *name;
		uint32_t gpio;
	} tbl[] = {
		{ "GPIO_SIM1_SIO",      128 },
		{ "GPIO_SIM1_SRST",     129 },
		{ "GPIO_SIM1_SCLK",     130 },
		{ "GPIO_SIM2_SCLK",     131 },
		{ "GPIO_SIM2_SRST",     132 },
		{ "GPIO_SIM2_SIO",      133 },
		{ "GPIO_SIM1_HOT_PLUG", 140 },
		{ "GPIO_SIM2_HOT_PLUG", 141 },
	};
	char key[64];
	size_t i, n;

	if (!name || !len || !gpio_out)
		return -EINVAL;
	n = min(len, sizeof(key) - 1);
	memcpy(key, name, n);
	key[n] = '\0';
	/* Trim trailing NULs */
	n = strlen(key);
	for (i = 0; i < ARRAY_SIZE(tbl); i++) {
		if (strcmp(key, tbl[i].name) == 0) {
			*gpio_out = tbl[i].gpio;
			return 0;
		}
	}
	return -ENOENT;
}

static int begonia_read_gpio_val(struct eccci_ccism *c, uint32_t gpio)
{
	uint32_t bank, bit, reg;

	if (!c->gpio_base || gpio >= 224U)
		return RPC_FS_FUNC_FAIL;
	bank = gpio / 32U;
	bit = gpio % 32U;
	reg = readl(c->gpio_base + MT6785_GPIO_DIN_OFF + bank * 0x10U);
	return (reg & BIT(bit)) ? 1 : 0;
}

static int begonia_lookup_eint_attr(const char *name, size_t len,
				    uint32_t qtype, int *val_out)
{
	/* Exact values from begonia stock dtbo fragment@40 & fragment@41 */
	char key[64];
	size_t n;
	int sim_idx = -1;

	if (!name || !val_out)
		return -13;
	n = min(len, sizeof(key) - 1);
	memcpy(key, name, n);
	key[n] = '\0';

	if (strcmp(key, "MD1_SIM1_HOT_PLUG_EINT") == 0)
		sim_idx = 0;
	else if (strcmp(key, "MD1_SIM2_HOT_PLUG_EINT") == 0)
		sim_idx = 1;
	else
		return ERR_SIM_EINT_QUERY_STRING;

	/*
	 * interrupts = <0 8> / <1 8> (IRQ_TYPE_LEVEL_LOW = 8 -> pola=0, sens=0)
	 * debounce = <0 100000> (100000 us / 1000 = 100 ms)
	 * sockettype = 0, dedicated = 0, src_pin = 1 (SIM1) / 2 (SIM2)
	 */
	switch (qtype) {
	case 0: /* SIM_EINT_NUM */
		*val_out = sim_idx;
		return 0;
	case 1: /* SIM_EINT_DEBOUNCE (ms) */
		*val_out = 100;
		return 0;
	case 2: /* SIM_EINT_POLA (IRQ_TYPE_LEVEL_LOW -> 0) */
		*val_out = 0;
		return 0;
	case 3: /* SIM_EINT_SENS (IRQ_TYPE_LEVEL_LOW -> 0) */
		*val_out = 0;
		return 0;
	case 4: /* SIM_EINT_SOCKE */
		*val_out = 0;
		return 0;
	case 5: /* SIM_EINT_DEDICATEDEN */
		*val_out = 0;
		return 0;
	case 6: /* SIM_EINT_SRCPIN */
		*val_out = sim_idx + 1;
		return 0;
	default:
		return ERR_SIM_EINT_QUERY_TYPE;
	}
}

/* ---- Q1 CCCI_RPC Responder ---- */

struct rpc_arg_ref {
	uint32_t len;
	const uint8_t *data;
};

static int ccism_build_rpc_reply(struct eccci_ccism *c,
				 uint32_t data0, uint32_t reserved, uint32_t op_id,
				 const struct rpc_arg_ref *out_args, uint32_t out_n,
				 uint8_t *buf, size_t cap, size_t *out_len)
{
	size_t off = 24U;
	uint32_t i;
	bool assert_bit = !c->hs3_ready;

	for (i = 0; i < out_n; i++) {
		uint32_t alen = (out_args[i].len + 3U) & ~3U;

		if (off + 4U + alen > cap)
			return -ENOSPC;
		off += 4U + alen;
	}

	write_ccci_hdr(buf, data0, (uint32_t)off, CCCI_CH_RPC_TX,
		       c->rpc_tx_seq, assert_bit, reserved);
	c->rpc_tx_seq = (uint16_t)((c->rpc_tx_seq + 1U) & 0x7FFFU);
	wr_le32(buf, 0x10, op_id | RPC_API_RESP_ID);
	wr_le32(buf, 0x14, out_n);

	off = 24U;
	for (i = 0; i < out_n; i++) {
		uint32_t alen = (out_args[i].len + 3U) & ~3U;

		wr_le32(buf, off, out_args[i].len);
		off += 4U;
		if (out_args[i].len && out_args[i].data)
			memcpy(buf + off, out_args[i].data, out_args[i].len);
		if (alen > out_args[i].len)
			memset(buf + off + out_args[i].len, 0, alen - out_args[i].len);
		off += alen;
	}
	*out_len = off;
	return 0;
}

static void ccism_handle_rpc_pkt(struct eccci_ccism *c, const uint8_t *pkt, size_t len)
{
	struct eccci_priv *priv = c->priv;
	uint32_t data0, reserved, op_id, para_num, i;
	struct rpc_arg_ref args[6], out_args[6];
	uint8_t words[4][4];
	uint8_t extra[128];
	size_t off = 24U, reply_len = 0;
	uint32_t out_n = 0;
	char name_dbg[48] = "-";
	int rc;

	if (len < 24U)
		return;

	data0 = rd_le32(pkt, 0x00);
	reserved = rd_le32(pkt, 0x0c);
	op_id = rd_le32(pkt, 0x10);
	para_num = rd_le32(pkt, 0x14);
	if (para_num > 6U) {
		dev_warn(priv->dev, "RPC bad para_num=%u op=0x%04x\n", para_num, op_id);
		return;
	}

	for (i = 0; i < para_num; i++) {
		uint32_t alen;

		if (len - off < 4U)
			return;
		args[i].len = rd_le32(pkt, off);
		off += 4U;
		alen = (args[i].len + 3U) & ~3U;
		if (alen > len - off)
			return;
		args[i].data = pkt + off;
		off += alen;
	}

	c->rpc_rx_cnt++;
	memset(words, 0, sizeof(words));
	memset(extra, 0, sizeof(extra));
	memset(out_args, 0, sizeof(out_args));

	if (para_num > 0 && args[0].len > 0 &&
	    (op_id == RPC_OP_GET_GPIO_NUM || op_id == RPC_OP_GET_EINT_ATTR ||
	     op_id == RPC_OP_GET_TDD_EINT_NUM || op_id == RPC_OP_GET_ADC_NUM)) {
		size_t n = min((size_t)args[0].len, sizeof(name_dbg) - 1);

		memcpy(name_dbg, args[0].data, n);
		name_dbg[n] = '\0';
	} else if (op_id == RPC_OP_QUERY_AP_SYS_PROP && para_num >= 1 && args[0].len >= 1) {
		size_t n = min((size_t)args[0].len, sizeof(name_dbg) - 1);

		memcpy(name_dbg, args[0].data, n);
		name_dbg[n] = '\0';
	} else if (op_id == RPC_OP_DTSI_QUERY && para_num >= 1 && args[0].len >= 66) {
		size_t n = min((size_t)64, sizeof(name_dbg) - 1);

		memcpy(name_dbg, args[0].data + 2, n);
		name_dbg[n] = '\0';
	}

	switch (op_id) {
	case RPC_OP_GET_GPIO_NUM: {
		int res = RPC_FS_FUNC_FAIL;
		uint32_t gnum = 0;

		if (para_num >= 2 && args[0].len >= 1) {
			if (begonia_lookup_gpio((const char *)args[0].data,
						args[0].len, &gnum) == 0)
				res = (int)gnum;
		} else {
			res = RPC_FS_PARAM_ERROR;
		}
		wr_le32(words[0], 0, (uint32_t)res);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 4, words[0] };
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] GET_GPIO_NUM '%s' -> %d\n", op_id, name_dbg, res);
		break;
	}
	case RPC_OP_GET_TDD_EINT_NUM:
	case RPC_OP_GET_ADC_NUM: {
		wr_le32(words[0], 0, (uint32_t)RPC_FS_FUNC_FAIL);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 4, words[0] };
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] '%s' -> %d\n", op_id, name_dbg, RPC_FS_FUNC_FAIL);
		break;
	}
	case RPC_OP_GET_EMI_CLK_TYPE: {
		wr_le32(words[0], 0, (uint32_t)RPC_FS_FUNC_FAIL);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[2] = (struct rpc_arg_ref){ 4, words[0] };
		out_n = 3;
		dev_info(priv->dev, "RPC[0x%04x] GET_EMI_CLK_TYPE -> %d\n", op_id, RPC_FS_FUNC_FAIL);
		break;
	}
	case RPC_OP_GET_EINT_ATTR: {
		int attr_val = 0, qrc = RPC_FS_PARAM_ERROR;
		uint32_t qtype = 0;

		if (para_num >= 3 && args[0].len >= 1 && args[2].len >= 4) {
			qtype = rd_le32(args[2].data, 0);
			qrc = begonia_lookup_eint_attr((const char *)args[0].data,
						       args[0].len, qtype, &attr_val);
		}
		if (qrc == 0) {
			wr_le32(words[0], 0, 0);
			wr_le32(words[1], 0, (uint32_t)attr_val);
			out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
			out_args[1] = (struct rpc_arg_ref){ 4, words[1] };
		} else {
			wr_le32(words[0], 0, (uint32_t)qrc);
			out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
			out_args[1] = (struct rpc_arg_ref){ 4, words[0] };
		}
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] GET_EINT_ATTR '%s' type=%u -> rc=%d val=%d\n",
			 op_id, name_dbg, qtype, qrc, attr_val);
		break;
	}
	case RPC_OP_GET_GPIO_VAL: {
		int val = RPC_FS_PARAM_ERROR;
		uint32_t gnum = 0;

		if (para_num == 1 && args[0].len >= 4) {
			gnum = rd_le32(args[0].data, 0);
			val = begonia_read_gpio_val(c, gnum);
		}
		wr_le32(words[0], 0, (uint32_t)val);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 4, words[0] };
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] GET_GPIO_VAL gpio=%u -> %d\n", op_id, gnum, val);
		break;
	}
	case RPC_OP_GET_ADC_VAL: {
		wr_le32(words[0], 0, (uint32_t)RPC_FS_FUNC_FAIL);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 4, words[0] };
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] GET_ADC_VAL -> -5\n", op_id);
		break;
	}
	case RPC_OP_GET_RF_CLK_BUF: {
		/* struct ccci_rpc_clkbuf_result = 18 bytes, is_clk_buf_from_pmic() == true */
		uint16_t cnt = 4;

		memcpy(extra, &cnt, 2);
		wr_le32(words[0], 0, 0);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 18, extra };
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] GET_RF_CLK_BUF -> pmic clkbuf cnt=4\n", op_id);
		break;
	}
	case RPC_OP_GET_GPIO_ADC: {
		/* Fill output with 0x0f (stock port_rpc.c failure default), resolve known GPIOs */
		uint32_t out_sz = 32U; /* v1: 3*4 + 3*4 + 4 + 4 = 32B */

		if (para_num == 1 && args[0].len > 200U)
			out_sz = 88U; /* v2: 10*4 + 10*4 + 4 + 4 = 88B */
		memset(extra, 0x0f, out_sz);
		wr_le32(words[0], 0, 0);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ out_sz, extra };
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] GET_GPIO_ADC in=%u -> out=%u\n",
			 op_id, para_num ? args[0].len : 0U, out_sz);
		break;
	}
	case RPC_OP_USIM2NFC: {
		extra[0] = (para_num >= 1 && args[0].len >= 1) ? args[0].data[0] : 0;
		wr_le32(words[0], 0, 0);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 1, extra };
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] USIM2NFC lock=%u -> ok\n", op_id, extra[0]);
		break;
	}
	case RPC_OP_DSP_EMI_MPU:
	case RPC_OP_CCCI_LHIF_MAP: {
		wr_le32(words[0], 0, 0);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 4, words[0] };
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] -> ok\n", op_id);
		break;
	}
	case RPC_OP_DTSI_QUERY: {
		/* struct ccci_rpc_md_dtsi_output = 68B (retValue u32 + retString[64]) */
		memset(extra, 0x0f, 68);
		if (para_num == 1 && args[0].len == 66) {
			uint8_t req_type = args[0].data[0];
			char prop[65];

			memcpy(prop, args[0].data + 2, 64);
			prop[64] = '\0';
			if (req_type == 1) {
				struct device_node *np = of_find_compatible_node(
					NULL, NULL, "mediatek,md_attr_node");
				uint32_t val = 0;

				if (np) {
					if (of_property_read_u32(np, prop, &val) == 0)
						wr_le32(extra, 0, val);
					of_node_put(np);
				}
			}
		}
		wr_le32(words[0], 0, 0);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 68, extra };
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] DTSI_QUERY '%s' -> 0x%08x\n",
			 op_id, name_dbg, rd_le32(extra, 0));
		break;
	}
	case RPC_OP_QUERY_AP_SYS_PROP: {
		/*
		 * ccci_rpcd IPC_RPC_QUERY_AP_SYS_PROPERTY returns:
		 *   arg0 = (int)strlen(val) (>= 1 on success; MD checks ret < 1 -> ASSERT!)
		 *   arg1 = NUL-terminated property value string (<= PROPERTY_VALUE_MAX=92)
		 */
		const char *val = "";
		uint32_t vlen = 0;

		if (strcmp(name_dbg, "ro.product.name") == 0 && md_product_name)
			val = md_product_name;
		vlen = (uint32_t)min_t(size_t, strlen(val), 91U);
		memcpy(extra, val, vlen);
		extra[vlen] = '\0';
		wr_le32(words[0], 0, vlen);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ vlen + 1U, extra };
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] QUERY_AP_SYS_PROP '%s' -> '%s' (ret=%u)\n",
			 op_id, name_dbg, (const char *)extra, vlen);
		break;
	}
	case RPC_OP_TRNG: {
		uint32_t rnd = get_random_u32();

		wr_le32(words[0], 0, 0);
		wr_le32(words[1], 0, rnd);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 4, words[1] };
		out_n = 2;
		dev_info(priv->dev, "RPC[0x%04x] TRNG -> ok\n", op_id);
		break;
	}
	case RPC_OP_QUERY_CARD_TYPE: {
		out_n = para_num;
		for (i = 0; i < out_n; i++)
			out_args[i] = args[i];
		dev_info(priv->dev, "RPC[0x%04x] QUERY_CARD_TYPE echo para=%u\n", op_id, out_n);
		break;
	}
	case RPC_OP_IT: {
		wr_le32(words[0], 0, 1);
		wr_le32(words[1], 0, 0xA5A5U);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 4, words[1] };
		out_n = 2;
		break;
	}
	default:
		dev_warn(priv->dev, "RPC[0x%04x] UNHANDLED para=%u len=%zu -> returning -5\n",
			 op_id, para_num, len);
		wr_le32(words[0], 0, (uint32_t)RPC_FS_FUNC_FAIL);
		out_args[0] = (struct rpc_arg_ref){ 4, words[0] };
		out_args[1] = (struct rpc_arg_ref){ 4, words[0] };
		out_n = 2;
		break;
	}

	rc = ccism_build_rpc_reply(c, data0, reserved, op_id, out_args, out_n,
				   c->tx_buf, CCISM_WORK_BUF_SIZE, &reply_len);
	if (rc == 0) {
		rc = ccism_ring_send_tx(c, 1, c->tx_buf, reply_len);
		if (rc == 0)
			c->rpc_tx_cnt++;
		else
			dev_warn(priv->dev, "RPC[0x%04x] Q1 TX failed: %d\n", op_id, rc);
	}
}

static void ccism_push_aud_pkt(struct eccci_ccism *c, const uint8_t *pkt, size_t len);

/* ---- Q0 Control / System / Status / Speech Audio Handler ---- */

static void ccism_handle_q0_pkt(struct eccci_ccism *c, const uint8_t *pkt, size_t len)
{
	struct eccci_priv *priv = c->priv;
	uint32_t d0 = rd_le32(pkt, 0x00);
	uint32_t d1 = rd_le32(pkt, 0x04);
	uint32_t w2 = rd_le32(pkt, 0x08);
	uint32_t res = rd_le32(pkt, 0x0c);
	uint16_t ch = (uint16_t)(w2 & CCCI_HDR_CH_MASK);

	if (ch == CCCI_CH_CONTROL_RX) {
		if (d1 == CCCI_MSG_MD_NORMAL_BOOT && res != CCCI_CHK_ID_HS1) {
			c->hs3_ready = true;
			c->hs3_boot_id = res;
			dev_info(priv->dev,
				 "=== MD1 HS3 BOOT READY! (boot_id=0x%08x d0=0x%08x) ===\n",
				 res, d0);
		} else if (d1 == CCCI_MSG_MD_EX || d1 == CCCI_MSG_MD_EX_REC_OK ||
			   d1 == CCCI_MSG_MD_EX_PASS) {
			c->ex_rx_cnt++;
			dev_warn(priv->dev,
				 "Q0 MD_EX msg=0x%08x d0=0x%08x res=0x%08x\n",
				 d1, d0, res);
		} else {
			dev_info(priv->dev,
				 "Q0 CTRL ch=%u d0=0x%08x d1=0x%08x res=0x%08x len=%zu\n",
				 ch, d0, d1, res, len);
		}
	} else if (ch == CCCI_CH_STATUS_RX) {
		/* Echo heartbeat immediately on CCCI_CH_STATUS_TX (68) */
		uint8_t hb[CCCI_HDR_SIZE];

		c->status_rx_cnt++;
		mutex_lock(&c->q0_send_lock);
		write_ccci_hdr(hb, d0, d1, CCCI_CH_STATUS_TX,
			       c->q0_tx_seq++, true, res);
		(void)ccism_ring_send_tx(c, 0, hb, sizeof(hb));
		mutex_unlock(&c->q0_send_lock);
	} else if (ch == CCCI_CH_PCM_RX) {
		ccism_push_aud_pkt(c, pkt, len);
	} else if (ch == CCCI_CH_SYSTEM_RX) {
		c->sys_rx_cnt++;
		dev_info(priv->dev,
			 "Q0 SYS d0=0x%08x d1=0x%08x res=0x%08x len=%zu\n",
			 d0, d1, res, len);
	} else {
		c->other_rx_cnt++;
		if (c->other_rx_cnt <= 32)
			dev_info(priv->dev,
				 "Q0 ch=%u d0=0x%08x d1=0x%08x res=0x%08x len=%zu\n",
				 ch, d0, d1, res, len);
	}
}

/* ---- Q0 Speech Audio Packet Ring (/dev/ccci_aud) & SHM (/dev/ccci_raw_audio) ---- */

static void ccism_push_aud_pkt(struct eccci_ccism *c, const uint8_t *pkt, size_t len)
{
	uint32_t rx_no;

	if (!c->aud_slots || len < CCCI_HDR_SIZE || len > FS_PKT_MAX_LEN) {
		c->aud_drop_cnt++;
		return;
	}
	mutex_lock(&c->aud_rx_lock);
	if (c->aud_count >= FS_PKT_SLOTS) {
		c->aud_drop_cnt++;
		mutex_unlock(&c->aud_rx_lock);
		return;
	}
	c->aud_slots[c->aud_tail].len = (uint32_t)len;
	memcpy(c->aud_slots[c->aud_tail].data, pkt, len);
	c->aud_tail = (c->aud_tail + 1U) % FS_PKT_SLOTS;
	c->aud_count++;
	rx_no = ++c->aud_rx_cnt;
	mutex_unlock(&c->aud_rx_lock);
	wake_up_interruptible(&c->aud_wait);

	if (rx_no <= 24U)
		dev_info(c->priv->dev,
			 "ccci_aud RX[%u]: len=%zu d0=0x%08x d1=0x%08x res=0x%08x\n",
			 rx_no, len, rd_le32(pkt, 0x00), rd_le32(pkt, 0x04),
			 rd_le32(pkt, 0x0c));
}

static ssize_t ccci_aud_read(struct file *filp, char __user *ubuf,
			     size_t count, loff_t *ppos)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, aud_misc);
	uint32_t plen;
	int ret;

	for (;;) {
		mutex_lock(&c->aud_rx_lock);
		if (c->aud_count > 0)
			break;
		mutex_unlock(&c->aud_rx_lock);
		if (c->stopping)
			return 0;
		if (filp->f_flags & O_NONBLOCK)
			return -EAGAIN;
		ret = wait_event_interruptible(c->aud_wait,
					       c->aud_count > 0 || c->stopping);
		if (ret)
			return ret;
	}

	plen = c->aud_slots[c->aud_head].len;
	if (count < plen) {
		mutex_unlock(&c->aud_rx_lock);
		return -EINVAL;
	}
	if (copy_to_user(ubuf, c->aud_slots[c->aud_head].data, plen)) {
		mutex_unlock(&c->aud_rx_lock);
		return -EFAULT;
	}
	c->aud_head = (c->aud_head + 1U) % FS_PKT_SLOTS;
	c->aud_count--;
	mutex_unlock(&c->aud_rx_lock);
	return (ssize_t)plen;
}

static ssize_t ccci_aud_write(struct file *filp, const char __user *ubuf,
			      size_t count, loff_t *ppos)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, aud_misc);
	uint8_t *kbuf;
	uint32_t w2, tx_no;
	uint16_t ch, seq;
	int rc;

	if (count < CCCI_HDR_SIZE || count > FS_PKT_MAX_LEN)
		return -EINVAL;
	if (c->stopping)
		return -ENODEV;

	kbuf = kmalloc(count, GFP_KERNEL);
	if (!kbuf)
		return -ENOMEM;
	if (copy_from_user(kbuf, ubuf, count)) {
		kfree(kbuf);
		return -EFAULT;
	}

	w2 = rd_le32(kbuf, 0x08);
	ch = (uint16_t)(w2 & CCCI_HDR_CH_MASK);
	if (ch != CCCI_CH_PCM_TX) {
		kfree(kbuf);
		return -EINVAL;
	}

	mutex_lock(&c->q0_send_lock);
	seq = c->q0_tx_seq & 0x7FFFU;
	c->q0_tx_seq = (uint16_t)((c->q0_tx_seq + 1U) & 0x7FFFU);
	w2 = (w2 & CCCI_HDR_ASSERT_BIT) |
	     (((uint32_t)seq << CCCI_HDR_SEQ_SHIFT) & CCCI_HDR_SEQ_MASK) |
	     CCCI_CH_PCM_TX;
	wr_le32(kbuf, 0x08, w2);
	rc = ccism_ring_send_tx(c, 0, kbuf, count);
	if (!rc) {
		tx_no = ++c->aud_tx_cnt;
		if (tx_no <= 24U)
			dev_info(c->priv->dev,
				 "ccci_aud TX[%u]: len=%zu seq=%u d1=0x%08x res=0x%08x\n",
				 tx_no, count, seq, rd_le32(kbuf, 0x04),
				 rd_le32(kbuf, 0x0c));
	}
	mutex_unlock(&c->q0_send_lock);
	kfree(kbuf);
	return rc ? rc : (ssize_t)count;
}

static __poll_t ccci_aud_poll(struct file *filp, poll_table *wait)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, aud_misc);
	__poll_t mask = EPOLLOUT | EPOLLWRNORM;

	poll_wait(filp, &c->aud_wait, wait);
	if (c->stopping)
		return EPOLLHUP | EPOLLERR;
	mutex_lock(&c->aud_rx_lock);
	if (c->aud_count > 0)
		mask |= EPOLLIN | EPOLLRDNORM;
	mutex_unlock(&c->aud_rx_lock);
	return mask;
}

static long ccci_aud_ioctl(struct file *filp, unsigned int cmd, unsigned long arg)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, aud_misc);
	unsigned int state;

	switch (cmd) {
	case CCCI_IOC_GET_MD_STATE:
		state = (c->hs3_ready && !c->stopping) ? 2U : 0U;
		return put_user(state, (unsigned int __user *)arg);
	default:
		return -ENOTTY;
	}
}

static const struct file_operations ccci_aud_fops = {
	.owner          = THIS_MODULE,
	.open           = nonseekable_open,
	.read           = ccci_aud_read,
	.write          = ccci_aud_write,
	.poll           = ccci_aud_poll,
	.unlocked_ioctl = ccci_aud_ioctl,
	.compat_ioctl   = compat_ptr_ioctl,
};

static long ccci_raw_aud_ioctl(struct file *filp, unsigned int cmd, unsigned long arg)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, raw_aud_misc);
	unsigned int val;

	switch (cmd) {
	case CCCI_IOC_GET_MD_STATE:
		val = (c->hs3_ready && !c->stopping) ? 2U : 0U;
		return put_user(val, (unsigned int __user *)arg);
	case CCCI_IOC_GET_RAW_AUD_SIZE:
		val = c->raw_aud_size;
		return put_user(val, (unsigned int __user *)arg);
	default:
		return -ENOTTY;
	}
}

static int ccci_raw_aud_mmap(struct file *filp, struct vm_area_struct *vma)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, raw_aud_misc);
	unsigned long map_size = vma->vm_end - vma->vm_start;
	unsigned long avail = PAGE_ALIGN_DOWN(c->raw_aud_size);

	if (!c->raw_aud_phy || !avail)
		return -ENODEV;
	if (vma->vm_pgoff != 0 || !map_size || map_size > avail)
		return -EINVAL;

	vma->vm_page_prot = pgprot_writecombine(vma->vm_page_prot);
	return remap_pfn_range(vma, vma->vm_start,
			       PFN_DOWN(c->raw_aud_phy),
			       map_size, vma->vm_page_prot);
}

static const struct file_operations ccci_raw_aud_fops = {
	.owner          = THIS_MODULE,
	.open           = nonseekable_open,
	.mmap           = ccci_raw_aud_mmap,
	.unlocked_ioctl = ccci_raw_aud_ioctl,
	.compat_ioctl   = compat_ptr_ioctl,
};

/* ---- Q4 FS Packet Push & /dev/ccci_fs0 ---- */

static void ccism_push_fs_pkt(struct eccci_ccism *c, const uint8_t *pkt, size_t len)
{
	if (!c->fs_slots || len > FS_PKT_MAX_LEN) {
		c->fs_drop_cnt++;
		return;
	}
	mutex_lock(&c->fs_rx_lock);
	if (c->fs_count >= FS_PKT_SLOTS) {
		c->fs_drop_cnt++;
		mutex_unlock(&c->fs_rx_lock);
		return;
	}
	c->fs_slots[c->fs_tail].len = (uint32_t)len;
	memcpy(c->fs_slots[c->fs_tail].data, pkt, len);
	c->fs_tail = (c->fs_tail + 1U) % FS_PKT_SLOTS;
	c->fs_count++;
	c->fs_rx_cnt++;
	mutex_unlock(&c->fs_rx_lock);
	wake_up_interruptible(&c->fs_wait);
}

static ssize_t ccci_fs_read(struct file *filp, char __user *ubuf,
			    size_t count, loff_t *ppos)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, fs_misc);
	uint32_t plen;
	int ret;

	for (;;) {
		mutex_lock(&c->fs_rx_lock);
		if (c->fs_count > 0)
			break;
		mutex_unlock(&c->fs_rx_lock);
		if (c->stopping)
			return 0;
		if (filp->f_flags & O_NONBLOCK)
			return -EAGAIN;
		ret = wait_event_interruptible(c->fs_wait,
					       c->fs_count > 0 || c->stopping);
		if (ret)
			return ret;
	}

	plen = c->fs_slots[c->fs_head].len;
	if (count < plen) {
		mutex_unlock(&c->fs_rx_lock);
		return -EINVAL;
	}
	if (copy_to_user(ubuf, c->fs_slots[c->fs_head].data, plen)) {
		mutex_unlock(&c->fs_rx_lock);
		return -EFAULT;
	}
	c->fs_head = (c->fs_head + 1U) % FS_PKT_SLOTS;
	c->fs_count--;
	mutex_unlock(&c->fs_rx_lock);
	return (ssize_t)plen;
}

static ssize_t ccci_fs_write(struct file *filp, const char __user *ubuf,
			     size_t count, loff_t *ppos)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, fs_misc);
	uint8_t *kbuf;
	uint32_t w2;
	uint16_t ch;
	bool assert_bit;
	int rc;

	if (count < CCCI_HDR_SIZE || count > FS_PKT_MAX_LEN)
		return -EINVAL;

	kbuf = kmalloc(count, GFP_KERNEL);
	if (!kbuf)
		return -ENOMEM;
	if (copy_from_user(kbuf, ubuf, count)) {
		kfree(kbuf);
		return -EFAULT;
	}

	/* Stamp monotonic FS TX sequence & assert_bit into CCCI header word2 */
	w2 = rd_le32(kbuf, 0x08);
	ch = (uint16_t)(w2 & CCCI_HDR_CH_MASK);
	if (ch == 0)
		ch = CCCI_CH_FS_TX;
	assert_bit = !c->hs3_ready;
	w2 = ((uint32_t)ch & CCCI_HDR_CH_MASK) |
	     (((uint32_t)c->fs_tx_seq << CCCI_HDR_SEQ_SHIFT) & CCCI_HDR_SEQ_MASK) |
	     (assert_bit ? CCCI_HDR_ASSERT_BIT : 0U);
	c->fs_tx_seq = (uint16_t)((c->fs_tx_seq + 1U) & 0x7FFFU);
	wr_le32(kbuf, 0x08, w2);

	rc = ccism_ring_send_tx(c, 4, kbuf, count);
	kfree(kbuf);
	if (rc)
		return rc;
	c->fs_tx_cnt++;
	return (ssize_t)count;
}

static __poll_t ccci_fs_poll(struct file *filp, poll_table *wait)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, fs_misc);
	__poll_t mask = EPOLLOUT | EPOLLWRNORM;

	poll_wait(filp, &c->fs_wait, wait);
	mutex_lock(&c->fs_rx_lock);
	if (c->fs_count > 0)
		mask |= EPOLLIN | EPOLLRDNORM;
	mutex_unlock(&c->fs_rx_lock);
	return mask;
}

static const struct file_operations ccci_fs_fops = {
	.owner = THIS_MODULE,
	.read  = ccci_fs_read,
	.write = ccci_fs_write,
	.poll  = ccci_fs_poll,
};

/* ---- Q5 AT / UART2 Byte Stream & /dev/ccci_at0 ---- */

static void ccism_push_at_bytes(struct eccci_ccism *c, const uint8_t *payload, size_t len)
{
	unsigned long flags;
	unsigned int pushed;

	if (!len)
		return;
	spin_lock_irqsave(&c->at_rx_lock, flags);
	pushed = kfifo_in(&c->at_rx_fifo, payload, len);
	c->at_rx_cnt++;
	if (pushed < len)
		c->at_drop_cnt++;
	spin_unlock_irqrestore(&c->at_rx_lock, flags);
	wake_up_interruptible(&c->at_wait);
}

static ssize_t ccci_at_read(struct file *filp, char __user *ubuf,
			    size_t count, loff_t *ppos)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, at_misc);
	uint8_t tmp[1024];
	unsigned long flags;
	unsigned int got;
	int ret;

	if (!count)
		return 0;
	if (count > sizeof(tmp))
		count = sizeof(tmp);

	for (;;) {
		spin_lock_irqsave(&c->at_rx_lock, flags);
		got = kfifo_out(&c->at_rx_fifo, tmp, count);
		spin_unlock_irqrestore(&c->at_rx_lock, flags);
		if (got)
			break;
		if (c->stopping)
			return 0;
		if (filp->f_flags & O_NONBLOCK)
			return -EAGAIN;
		ret = wait_event_interruptible(c->at_wait,
					       !kfifo_is_empty(&c->at_rx_fifo) || c->stopping);
		if (ret)
			return ret;
	}
	if (copy_to_user(ubuf, tmp, got))
		return -EFAULT;
	return (ssize_t)got;
}

static ssize_t ccci_at_write(struct file *filp, const char __user *ubuf,
			     size_t count, loff_t *ppos)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, at_misc);
	uint8_t *pkt;
	size_t done = 0;

	if (!count)
		return 0;
	pkt = kmalloc(CCCI_HDR_SIZE + AT_MAX_TX_CHUNK, GFP_KERNEL);
	if (!pkt)
		return -ENOMEM;

	while (done < count) {
		size_t chunk = min(count - done, (size_t)AT_MAX_TX_CHUNK);
		int rc;

		if (copy_from_user(pkt + CCCI_HDR_SIZE, ubuf + done, chunk)) {
			kfree(pkt);
			return done ? (ssize_t)done : -EFAULT;
		}
		write_ccci_hdr(pkt, 0, (uint32_t)(CCCI_HDR_SIZE + chunk),
			       CCCI_CH_UART2_TX, c->at_tx_seq, true, 0);
		c->at_tx_seq = (uint16_t)((c->at_tx_seq + 1U) & 0x7FFFU);
		rc = ccism_ring_send_tx(c, 5, pkt, CCCI_HDR_SIZE + chunk);
		if (rc) {
			kfree(pkt);
			return done ? (ssize_t)done : rc;
		}
		c->at_tx_cnt++;
		done += chunk;
	}
	kfree(pkt);
	return (ssize_t)done;
}

static __poll_t ccci_at_poll(struct file *filp, poll_table *wait)
{
	struct eccci_ccism *c = container_of(filp->private_data,
					     struct eccci_ccism, at_misc);
	__poll_t mask = EPOLLOUT | EPOLLWRNORM;
	unsigned long flags;

	poll_wait(filp, &c->at_wait, wait);
	spin_lock_irqsave(&c->at_rx_lock, flags);
	if (!kfifo_is_empty(&c->at_rx_fifo))
		mask |= EPOLLIN | EPOLLRDNORM;
	spin_unlock_irqrestore(&c->at_rx_lock, flags);
	return mask;
}

static const struct file_operations ccci_at_fops = {
	.owner = THIS_MODULE,
	.read  = ccci_at_read,
	.write = ccci_at_write,
	.poll  = ccci_at_poll,
};

/* ---- Main CCISM RX Worker (drains Q0, Q1, Q4, Q5, Q2/Q3/Q6/Q8) ---- */

static void ccism_drain_queue(struct eccci_ccism *c, uint32_t q)
{
	struct eccci_priv *priv = c->priv;
	uint32_t budget;

	if (c->qg[q].rx_sz == 0)
		return;

	for (budget = 0; budget < 64 && !c->stopping; budget++) {
		size_t plen = 0;
		int rc = ccism_ring_dequeue_rx(c, q, c->rx_buf,
					       CCISM_WORK_BUF_SIZE, &plen);
		uint16_t ch;

		if (rc == -EAGAIN)
			break;
		if (rc) {
			dev_warn_ratelimited(priv->dev,
					     "CCISM Q%u dequeue err=%d len=%zu\n",
					     q, rc, plen);
			break;
		}
		ch = (uint16_t)(rd_le32(c->rx_buf, 0x08) & CCCI_HDR_CH_MASK);

		if (q == 0) {
			ccism_handle_q0_pkt(c, c->rx_buf, plen);
		} else if (q == 1 && ch == CCCI_CH_RPC_RX) {
			ccism_handle_rpc_pkt(c, c->rx_buf, plen);
		} else if (q == 4 && ch == CCCI_CH_FS_RX) {
			ccism_push_fs_pkt(c, c->rx_buf, plen);
		} else if (q == 5 && ch == CCCI_CH_UART2_RX) {
			if (plen > CCCI_HDR_SIZE)
				ccism_push_at_bytes(c, c->rx_buf + CCCI_HDR_SIZE,
						    plen - CCCI_HDR_SIZE);
		} else {
			c->other_rx_cnt++;
			if (c->other_rx_cnt <= 24)
				dev_info(priv->dev,
					 "CCISM Q%u ch=%u len=%zu d0=0x%08x d1=0x%08x res=0x%08x\n",
					 q, ch, plen, rd_le32(c->rx_buf, 0),
					 rd_le32(c->rx_buf, 4), rd_le32(c->rx_buf, 12));
		}
	}
}

static void eccci_ccism_rx_work(struct work_struct *work)
{
	struct eccci_ccism *c = container_of(work, struct eccci_ccism, rx_work);
	static const uint32_t order[] = { 0, 1, 4, 5, 2, 3, 6, 8 };
	int qmask;
	size_t i;

	if (c->stopping || !c->priv->smem_va)
		return;

	qmask = atomic_xchg(&c->pending_qmask, 0);
	/* Always scan Q0, Q1, Q4, Q5 plus any notified queues */
	qmask |= BIT(0) | BIT(1) | BIT(4) | BIT(5);

	for (i = 0; i < ARRAY_SIZE(order); i++) {
		uint32_t q = order[i];

		if (qmask & BIT(q))
			ccism_drain_queue(c, q);
	}
}

void eccci_ccism_on_irq(struct eccci_priv *priv, uint32_t rchnum)
{
	struct eccci_ccism *c;

	if (!priv || !priv->ccism)
		return;
	c = priv->ccism;
	if (c->stopping)
		return;
	atomic_or((int)(rchnum & 0xFFFFU), &c->pending_qmask);
	queue_work(c->wq, &c->rx_work);
}

int eccci_ccism_dump_ro(struct seq_file *m, struct eccci_priv *priv)
{
	struct eccci_ccism *c = priv ? priv->ccism : NULL;
	uint32_t q;

	if (!c) {
		seq_puts(m, "ccism: not initialized\n");
		return 0;
	}
	seq_printf(m, "hs3_ready: %s (boot_id=0x%08x)\n",
		   c->hs3_ready ? "true" : "false", c->hs3_boot_id);
	seq_printf(m, "rpc: rx=%u tx=%u seq=%u\n",
		   c->rpc_rx_cnt, c->rpc_tx_cnt, c->rpc_tx_seq);
	seq_printf(m, "fs:  rx=%u tx=%u drop=%u queued=%u seq=%u\n",
		   c->fs_rx_cnt, c->fs_tx_cnt, c->fs_drop_cnt, c->fs_count, c->fs_tx_seq);
	seq_printf(m, "at:  rx=%u tx=%u drop=%u fifo=%u seq=%u\n",
		   c->at_rx_cnt, c->at_tx_cnt, c->at_drop_cnt,
		   kfifo_len(&c->at_rx_fifo), c->at_tx_seq);
	seq_printf(m, "q0:  sys=%u status=%u ex=%u aud_rx=%u aud_tx=%u aud_drop=%u aud_q=%u other=%u\n",
		   c->sys_rx_cnt, c->status_rx_cnt, c->ex_rx_cnt,
		   c->aud_rx_cnt, c->aud_tx_cnt, c->aud_drop_cnt, c->aud_count,
		   c->other_rx_cnt);

	if (priv->smem_va) {
		rmb();
		for (q = 0; q <= 8; q++) {
			uint8_t *b = ccism_q_base(c, q);

			if (!b || c->qg[q].rx_sz == 0)
				continue;
			seq_printf(m, "Q%u: rx_r=%u rx_w=%u rx_len=%u tx_r=%u tx_w=%u tx_len=%u\n",
				   q, rd_le32(b, 0x08), rd_le32(b, 0x0c), rd_le32(b, 0x10),
				   rd_le32(b, 0x14), rd_le32(b, 0x18), rd_le32(b, 0x1c));
		}
		{
			const uint8_t *mdccci = (const uint8_t *)priv->smem_va;
			const uint8_t *mdss = (const uint8_t *)priv->smem_va + 0x0800U;
			uint32_t ver = rd_le32(mdss, 0x00);
			uint32_t off;

			seq_printf(m, "MDCCCI_DBG: w0=0x%08x w1=0x%08x seqerr=0x%08x\n",
				   rd_le32(mdccci, 0x00), rd_le32(mdccci, 0x04),
				   rd_le32(mdccci, 0x34));
			if ((ver & 0xFFFF0000U) == 0xAB000000U) {
				uint32_t cores = rd_le32(mdss, 0x04);

				seq_printf(m, "EX_OVERVIEW: ver=0x%08x cores=%u\n", ver, cores);
				for (off = 0; off < 0x240U; off += 16U) {
					char asc[17];
					uint32_t k;

					for (k = 0; k < 16U; k++) {
						uint8_t b = mdss[off + k];

						asc[k] = (b >= 32 && b < 127) ? (char)b : '.';
					}
					asc[16] = '\0';
					seq_printf(m, "  mdss+0x%03x: %08x %08x %08x %08x  |%s|\n",
						   off,
						   rd_le32(mdss, off + 0),
						   rd_le32(mdss, off + 4),
						   rd_le32(mdss, off + 8),
						   rd_le32(mdss, off + 12),
						   asc);
				}
			}
		}
	}
	return 0;
}

int eccci_ccism_init(struct eccci_priv *priv)
{
	struct eccci_ccism *c;
	uint32_t q, off = 0;
	int ret;

	if (priv->ccism)
		return 0;

	c = kzalloc(sizeof(*c), GFP_KERNEL);
	if (!c)
		return -ENOMEM;

	c->priv = priv;
	mutex_init(&c->ccif_tx_lock);
	mutex_init(&c->q0_send_lock);
	mutex_init(&c->fs_rx_lock);
	init_waitqueue_head(&c->fs_wait);
	mutex_init(&c->aud_rx_lock);
	init_waitqueue_head(&c->aud_wait);
	spin_lock_init(&c->at_rx_lock);
	init_waitqueue_head(&c->at_wait);
	INIT_KFIFO(c->at_rx_fifo);
	atomic_set(&c->pending_qmask, 0);

	for (q = 0; q < CCISM_QUEUE_NUM; q++) {
		mutex_init(&c->q_tx_lock[q]);
		c->qg[q].off = off;
		c->qg[q].rx_sz = mt6785_rx_q[q];
		c->qg[q].tx_sz = mt6785_tx_q[q];
		c->qg[q].span = CCISM_RB_CTL_LEN + mt6785_rx_q[q] + mt6785_tx_q[q];
		off += c->qg[q].span;
	}

	c->rx_buf = kmalloc(CCISM_WORK_BUF_SIZE, GFP_KERNEL);
	c->tx_buf = kmalloc(CCISM_WORK_BUF_SIZE, GFP_KERNEL);
	c->fs_slots = vzalloc(sizeof(*c->fs_slots) * FS_PKT_SLOTS);
	c->aud_slots = vzalloc(sizeof(*c->aud_slots) * FS_PKT_SLOTS);
	if (!c->rx_buf || !c->tx_buf || !c->fs_slots || !c->aud_slots) {
		ret = -ENOMEM;
		goto err_free;
	}

	c->gpio_base = ioremap(MT6785_GPIO_BASE, 0x1000);
	c->wq = alloc_ordered_workqueue("mtk_eccci_ccism", 0);
	if (!c->wq) {
		ret = -ENOMEM;
		goto err_free;
	}
	INIT_WORK(&c->rx_work, eccci_ccism_rx_work);

	c->fs_misc.minor = MISC_DYNAMIC_MINOR;
	c->fs_misc.name = "ccci_fs0";
	c->fs_misc.fops = &ccci_fs_fops;
	c->fs_misc.mode = 0600;
	ret = misc_register(&c->fs_misc);
	if (ret) {
		dev_warn(priv->dev, "misc_register(ccci_fs0) failed: %d\n", ret);
		goto err_wq;
	}
	c->fs_misc_reg = true;

	c->at_misc.minor = MISC_DYNAMIC_MINOR;
	c->at_misc.name = "ccci_at0";
	c->at_misc.fops = &ccci_at_fops;
	c->at_misc.mode = 0660;
	ret = misc_register(&c->at_misc);
	if (ret) {
		dev_warn(priv->dev, "misc_register(ccci_at0) failed: %d\n", ret);
		goto err_fs;
	}
	c->at_misc_reg = true;

	c->aud_misc.minor = MISC_DYNAMIC_MINOR;
	c->aud_misc.name = "ccci_aud";
	c->aud_misc.fops = &ccci_aud_fops;
	c->aud_misc.mode = 0600;
	ret = misc_register(&c->aud_misc);
	if (ret) {
		dev_warn(priv->dev, "misc_register(ccci_aud) failed: %d\n", ret);
	} else {
		c->aud_misc_reg = true;
	}

	{
		const struct eccci_mem_region *nc = &priv->mem[2]; /* mblock-20-ap_md_nc_smem */
		uint64_t nc_base = nc->found_in_dt ? nc->actual_base : nc->expected_base;
		uint64_t nc_size = nc->found_in_dt ? nc->actual_size : nc->expected_size;

		if (nc_base && nc_size >= CCISM_SMEM_OFF_AUDIO + CCISM_SMEM_SIZE_AUDIO) {
			c->raw_aud_phy = nc_base + CCISM_SMEM_OFF_AUDIO;
			c->raw_aud_size = CCISM_SMEM_SIZE_AUDIO;
			c->raw_aud_misc.minor = MISC_DYNAMIC_MINOR;
			c->raw_aud_misc.name = "ccci_raw_audio";
			c->raw_aud_misc.fops = &ccci_raw_aud_fops;
			c->raw_aud_misc.mode = 0600;
			ret = misc_register(&c->raw_aud_misc);
			if (ret)
				dev_warn(priv->dev, "misc_register(ccci_raw_audio) failed: %d\n", ret);
			else
				c->raw_aud_misc_reg = true;
		}
	}

	priv->ccism = c;
	dev_info(priv->dev, "CCISM engine ready: /dev/ccci_fs0 (Q4), /dev/ccci_at0 (Q5), /dev/ccci_aud (Q0 ch4/5), /dev/ccci_raw_audio (0x%x), RPC (Q1), HS3 (Q0)\n",
		 c->raw_aud_size);
	return 0;

err_fs:
	misc_deregister(&c->fs_misc);
err_wq:
	destroy_workqueue(c->wq);
err_free:
	if (c->gpio_base)
		iounmap(c->gpio_base);
	vfree(c->aud_slots);
	vfree(c->fs_slots);
	kfree(c->tx_buf);
	kfree(c->rx_buf);
	kfree(c);
	return ret;
}

void eccci_ccism_exit(struct eccci_priv *priv)
{
	struct eccci_ccism *c;

	if (!priv || !priv->ccism)
		return;
	c = priv->ccism;
	c->stopping = true;
	wake_up_interruptible(&c->fs_wait);
	wake_up_interruptible(&c->aud_wait);
	wake_up_interruptible(&c->at_wait);
	if (c->wq) {
		cancel_work_sync(&c->rx_work);
		destroy_workqueue(c->wq);
	}
	if (c->raw_aud_misc_reg)
		misc_deregister(&c->raw_aud_misc);
	if (c->aud_misc_reg)
		misc_deregister(&c->aud_misc);
	if (c->at_misc_reg)
		misc_deregister(&c->at_misc);
	if (c->fs_misc_reg)
		misc_deregister(&c->fs_misc);
	if (c->gpio_base)
		iounmap(c->gpio_base);
	vfree(c->aud_slots);
	vfree(c->fs_slots);
	kfree(c->tx_buf);
	kfree(c->rx_buf);
	kfree(c);
	priv->ccism = NULL;
}
