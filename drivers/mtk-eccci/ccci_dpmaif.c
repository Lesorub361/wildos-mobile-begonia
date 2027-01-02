// SPDX-License-Identifier: GPL-2.0-only
/*
 * MediaTek MT6785 (begonia, MD_GENERATION=6295 / Gen95) DPMAIF + CCMNI
 * raw-IP network data-plane driver for mainline Linux 7.4.
 *
 * Implements the exact MT6785 Gen95 (non-MT6297) hardware register map and
 * 12-byte DL PIT / 8-byte DL BAT / 8-byte UL DRB descriptors verified from
 * begonia-q-oss (dpmaif_reg.h, dpmaif_drv.c, dpmaif_begonia.c).
 *
 * Exposes raw-IP net_devices ccmni0..ccmni1 (ARPHRD_NONE, IFF_POINTOPOINT |
 * IFF_NOARP). Uses hardware GIC_SPI 199 IRQ when present in DT, with an
 * adaptive hrtimer+workqueue fallback when running on an older DTB.
 */

#include <linux/atomic.h>
#include <linux/delay.h>
#include <linux/dma-mapping.h>
#include <linux/errno.h>
#include <linux/hrtimer.h>
#include <linux/if_arp.h>
#include <linux/if_ether.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/kernel.h>
#include <linux/moduleparam.h>
#include <linux/netdevice.h>
#include <linux/seq_file.h>
#include <linux/skbuff.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/version.h>
#include <linux/workqueue.h>

#include "mt6785_modem_hw.h"
#include "mtk_eccci.h"

static bool md_dpmaif_net = true;
module_param(md_dpmaif_net, bool, 0444);
MODULE_PARM_DESC(md_dpmaif_net, "Initialize MT6785 Gen95 DPMAIF hardware and ccmni0..1 netdevs (default: true)");

/* MT6785 Gen95 DPMAIF physical register windows (mt6785.dts) */
#define DPMAIF_AO_UL_PHYS		0x10014000UL
#define DPMAIF_AO_DL_PHYS		0x10014400UL
#define DPMAIF_PD_UL_PHYS		0x1022D000UL
#define DPMAIF_PD_DL_PHYS		0x1022D100UL
#define DPMAIF_PD_MISC_PHYS		0x1022D400UL
#define DPMAIF_REG_WIN_SZ		0x1000UL

/* AO_DL registers (+0x10014400) */
#define DPMAIF_AO_DL_PKTINFO_CON0	0x0000U
#define DPMAIF_AO_DL_PKTINFO_CON1	0x0004U
#define DPMAIF_AO_DL_PKTINFO_CON2	0x0008U
#define DPMAIF_AO_DL_RDY_CHK_THRES	0x000CU
#define DPMAIF_AO_DL_BAT_STA0		0x0010U
#define DPMAIF_AO_DL_BAT_STA1		0x0014U
#define DPMAIF_AO_DL_BAT_STA2		0x0018U
#define DPMAIF_AO_DL_PIT_STA0		0x0020U
#define DPMAIF_AO_DL_PIT_STA1		0x0024U
#define DPMAIF_AO_DL_PIT_STA2		0x0028U
#define DPMAIF_AO_DL_PIT_STA3		0x002CU

/* PD_UL registers (+0x1022D000) */
#define DPMAIF_PD_UL_CHNL_ARB0		0x0010U
#define DPMAIF_PD_UL_CHNL_CON0(q)	(0x0020U + 0x10U * (q))
#define DPMAIF_PD_UL_CHNL_CON1(q)	(0x0024U + 0x10U * (q))
#define DPMAIF_PD_UL_CHNL_STA0(q)	(0x0060U + 0x04U * (q))
#define DPMAIF_PD_UL_DBG_STA2		0x0088U
#define DPMAIF_PD_UL_ADD_DESC_CH(q)	(0x00B0U + 0x04U * (q))

/* PD_DL registers (+0x1022D100) */
#define DPMAIF_PD_DL_BAT_INIT		0x0000U
#define DPMAIF_PD_DL_BAT_ADD		0x0004U
#define DPMAIF_PD_DL_BAT_INIT_CON0	0x0008U
#define DPMAIF_PD_DL_BAT_INIT_CON1	0x000CU
#define DPMAIF_PD_DL_PIT_INIT		0x0020U
#define DPMAIF_PD_DL_PIT_ADD		0x0024U
#define DPMAIF_PD_DL_PIT_INIT_CON0	0x0028U
#define DPMAIF_PD_DL_PIT_INIT_CON1	0x002CU
#define DPMAIF_PD_DL_PIT_INIT_CON3	0x0034U
#define DPMAIF_PD_DL_DBG_STA1		0x00B4U

/* PD_MISC registers (+0x1022D400) */
#define DPMAIF_PD_AP_UL_L2TISAR0	0x0000U
#define DPMAIF_PD_AP_UL_L2TIMR0		0x0004U
#define DPMAIF_PD_AP_UL_L2TICR0		0x0008U
#define DPMAIF_PD_AP_UL_L2TISR0		0x000CU
#define DPMAIF_PD_AP_L1TISAR0		0x0010U
#define DPMAIF_PD_AP_DL_L2TISAR0	0x0050U
#define DPMAIF_PD_AP_DL_L2TIMR0		0x0054U
#define DPMAIF_PD_AP_DL_L2TIMCR0	0x0058U
#define DPMAIF_PD_AP_DL_L2TIMSR0	0x005CU
#define DPMAIF_PD_AP_IP_BUSY		0x0060U
#define DPMAIF_PD_AP_DLUL_IP_BUSY_MASK	0x0064U

/* Register bit definitions matching begonia-q-oss dpmaif_reg.h */
#define DPMAIF_DL_ADD_UPDATE		BIT(31)
#define DPMAIF_DL_ADD_NOT_READY		BIT(31)
#define DPMAIF_DL_BAT_INIT_ALLSET	BIT(0)
#define DPMAIF_DL_BAT_INIT_EN		BIT(31)
#define DPMAIF_DL_BAT_INIT_NOT_READY	BIT(31)
#define DPMAIF_DL_PIT_INIT_ALLSET	BIT(0)
#define DPMAIF_DL_PIT_INIT_EN		BIT(31)
#define DPMAIF_DL_PIT_INIT_NOT_READY	BIT(31)
#define DPMAIF_BAT_EN_MSK		BIT(16)
#define DPMAIF_PIT_EN_MSK		BIT(0)
#define DPMAIF_PKT_ALIGN_EN		BIT(23)
#define DPMAIF_UL_ADD_UPDATE		BIT(31)
#define DPMAIF_UL_ADD_NOT_READY		BIT(31)

#define DPMAIF_UL_INT_QDONE_MSK		0x0000000FU
#define DPMAIF_UL_INT_ERR_ALL_MSK	0x000FFF00U
#define DPMAIF_AP_UL_L2INTR_EN		(DPMAIF_UL_INT_QDONE_MSK | DPMAIF_UL_INT_ERR_ALL_MSK)
#define DPMAIF_DL_INT_QDONE_MSK		BIT(0)
#define DPMAIF_DL_INT_SKB_LEN_ERR	BIT(1)
#define DPMAIF_DL_INT_MTU_ERR		BIT(6)
#define DPMAIF_AP_DL_L2INTR_EN		(DPMAIF_DL_INT_QDONE_MSK | DPMAIF_DL_INT_SKB_LEN_ERR | DPMAIF_DL_INT_MTU_ERR)

/* Ring geometry (Gen95 MT6785) */
#define DPMAIF_CCMNI_NUM		2U
#define DPMAIF_TXQ_NUM			4U
#define DPMAIF_BAT_CNT			1024U
#define DPMAIF_PIT_CNT			2048U
#define DPMAIF_DRB_CNT			1024U
#define DPMAIF_BAT_BUF_SZ		3584U	/* 128 * 28, fits entire MTU without frag BAT */
#define DPMAIF_HW_MTU_SZ		(3072U + 8U)
#define DPMAIF_UL_DRB_WORDS		2U	/* 8 bytes = 2 x 32-bit words */

#define DES_PT_PD			0U
#define DES_PT_MSG			1U
#define DES_DTYP_PD			0U
#define DES_DTYP_MSG			1U

/* Exact Gen95 (MD_GENERATION < 6297) hardware descriptors */
struct dpmaif_pit_pd {
	uint32_t hdr;		/* b0:pt(0), b1:c_bit, b2:buf_type, b3..15:bid, b16..31:data_len */
	uint32_t addr_lo;
	uint32_t addr_hi;	/* b0..7:addr_ext */
} __packed;

struct dpmaif_pit_msg {
	uint32_t hdr;		/* b0:pt(1), b1:c_bit, b2..3:csum, b4:err, b16..23:ch_id, b24..26:net_type */
	uint32_t info;
	uint32_t resv;
} __packed;

struct dpmaif_bat_entry {
	uint32_t addr_lo;
	uint32_t addr_hi;	/* b0..7:addr_ext */
} __packed;

struct dpmaif_drb_entry {
	uint32_t w0;
	uint32_t w1;
} __packed;

_Static_assert(sizeof(struct dpmaif_pit_pd) == 12, "Gen95 PIT must be 12 bytes");
_Static_assert(sizeof(struct dpmaif_pit_msg) == 12, "Gen95 MSG PIT must be 12 bytes");
_Static_assert(sizeof(struct dpmaif_bat_entry) == 8, "Gen95 BAT must be 8 bytes");
_Static_assert(sizeof(struct dpmaif_drb_entry) == 8, "Gen95 DRB must be 8 bytes");

struct dpmaif_bat_sw {
	struct sk_buff *skb;
	dma_addr_t dma;
	uint32_t len;
};

struct dpmaif_drb_sw {
	struct sk_buff *skb;
	dma_addr_t dma;
	uint16_t len;
	uint8_t is_pd;
};

struct eccci_dpmaif;

struct eccci_ccmni_priv {
	struct eccci_dpmaif *dp;
	uint8_t if_id;
};

struct eccci_dpmaif {
	struct eccci_priv *priv;
	struct device *dev;

	void __iomem *ao_ul;
	void __iomem *ao_dl;
	void __iomem *pd_ul;
	void __iomem *pd_dl;
	void __iomem *pd_misc;

	int irq;
	bool irq_requested;
	bool hw_started;
	bool stopping;

	/* DL RX rings (Q0) */
	struct dpmaif_pit_pd *pit_va;
	dma_addr_t pit_dma;
	uint16_t pit_rd_idx;
	uint16_t pit_rel_idx;

	struct dpmaif_bat_entry *bat_va;
	dma_addr_t bat_dma;
	struct dpmaif_bat_sw *bat_sw;
	uint16_t bat_wr_idx;
	uint16_t bat_rel_idx;
	uint8_t cur_ch_id;

	/* UL TX rings (Q0..Q3, transmit on Q0) */
	struct dpmaif_drb_entry *drb_va[DPMAIF_TXQ_NUM];
	dma_addr_t drb_dma[DPMAIF_TXQ_NUM];
	struct dpmaif_drb_sw *drb_sw;
	uint16_t drb_wr_idx;
	uint16_t drb_rd_idx;
	uint16_t drb_rel_idx;
	spinlock_t tx_lock;

	/* Net devices ccmni0..1 & dynamic CCMNI channel binding for ccmni0 */
	struct net_device *ndev[DPMAIF_CCMNI_NUM];
	atomic_t active_if_id;
	atomic_t last_rx_ch;
	atomic_t last_drop_ch;

	/* Polling / IRQ workqueue */
	struct workqueue_struct *wq;
	struct work_struct poll_work;
	struct hrtimer poll_timer;
	unsigned long last_active_jiffies;

	/* Counters */
	atomic64_t irq_cnt;
	atomic64_t rx_pkts;
	atomic64_t rx_bytes;
	atomic64_t rx_drops;
	atomic64_t tx_pkts;
	atomic64_t tx_bytes;
	atomic64_t tx_drops;
	atomic64_t tx_freed;
};

static inline uint16_t ring_next(uint16_t idx, uint16_t step, uint16_t sz)
{
	uint32_t n = (uint32_t)idx + step;

	return (uint16_t)(n >= sz ? n - sz : n);
}

static inline uint16_t ring_readable(uint16_t rd, uint16_t wr, uint16_t sz)
{
	return (wr >= rd) ? (wr - rd) : (sz - rd + wr);
}

static inline uint16_t ring_writeable(uint16_t rel, uint16_t wr, uint16_t sz)
{
	return (wr < rel) ? (rel - wr - 1U) : (sz + rel - wr - 1U);
}

static int dpmaif_wait_bit_clear(void __iomem *reg, uint32_t mask, const char *tag,
				 struct device *dev)
{
	int tries;

	for (tries = 0; tries < 20000; tries++) {
		if ((readl(reg) & mask) == 0)
			return 0;
		udelay(1);
	}
	dev_warn(dev, "dpmaif timeout waiting clear %s (val=0x%08x)\n", tag, readl(reg));
	return -ETIMEDOUT;
}

static int dpmaif_dl_bat_add(struct eccci_dpmaif *d, uint16_t cnt)
{
	if (!cnt)
		return 0;
	if (dpmaif_wait_bit_clear(d->pd_dl + DPMAIF_PD_DL_BAT_ADD,
				  DPMAIF_DL_ADD_NOT_READY, "BAT_ADD pre", d->dev))
		return -ETIMEDOUT;
	writel(DPMAIF_DL_ADD_UPDATE | (uint32_t)cnt, d->pd_dl + DPMAIF_PD_DL_BAT_ADD);
	wmb();
	return dpmaif_wait_bit_clear(d->pd_dl + DPMAIF_PD_DL_BAT_ADD,
				     DPMAIF_DL_ADD_NOT_READY, "BAT_ADD post", d->dev);
}

static int dpmaif_dl_pit_add(struct eccci_dpmaif *d, uint16_t cnt)
{
	if (!cnt)
		return 0;
	if (dpmaif_wait_bit_clear(d->pd_dl + DPMAIF_PD_DL_PIT_ADD,
				  DPMAIF_DL_ADD_NOT_READY, "PIT_ADD pre", d->dev))
		return -ETIMEDOUT;
	writel(DPMAIF_DL_ADD_UPDATE | (uint32_t)cnt, d->pd_dl + DPMAIF_PD_DL_PIT_ADD);
	wmb();
	return dpmaif_wait_bit_clear(d->pd_dl + DPMAIF_PD_DL_PIT_ADD,
				     DPMAIF_DL_ADD_NOT_READY, "PIT_ADD post", d->dev);
}

static int dpmaif_ul_add_wcnt(struct eccci_dpmaif *d, uint8_t q, uint16_t words)
{
	void __iomem *reg = d->pd_ul + DPMAIF_PD_UL_ADD_DESC_CH(q);

	if (dpmaif_wait_bit_clear(reg, DPMAIF_UL_ADD_NOT_READY, "UL_ADD pre", d->dev))
		return -ETIMEDOUT;
	writel(DPMAIF_UL_ADD_UPDATE | (uint32_t)words, reg);
	wmb();
	return dpmaif_wait_bit_clear(reg, DPMAIF_UL_ADD_NOT_READY, "UL_ADD post", d->dev);
}

static int dpmaif_refill_bat(struct eccci_dpmaif *d, uint16_t cnt, gfp_t gfp)
{
	uint16_t i, cur = d->bat_wr_idx;
	uint16_t space = ring_writeable(d->bat_rel_idx, d->bat_wr_idx, DPMAIF_BAT_CNT);

	if (cnt > space)
		cnt = space;
	for (i = 0; i < cnt; i++) {
		struct sk_buff *skb = __dev_alloc_skb(DPMAIF_BAT_BUF_SZ, gfp);
		dma_addr_t dma;

		if (!skb)
			break;
		dma = dma_map_single(d->dev, skb->data, DPMAIF_BAT_BUF_SZ, DMA_FROM_DEVICE);
		if (dma_mapping_error(d->dev, dma)) {
			dev_kfree_skb_any(skb);
			break;
		}
		d->bat_va[cur].addr_lo = lower_32_bits(dma);
		d->bat_va[cur].addr_hi = upper_32_bits(dma) & 0xFFU;
		d->bat_sw[cur].skb = skb;
		d->bat_sw[cur].dma = dma;
		d->bat_sw[cur].len = DPMAIF_BAT_BUF_SZ;
		cur = ring_next(cur, 1, DPMAIF_BAT_CNT);
	}
	wmb();
	d->bat_wr_idx = cur;
	return i;
}

static void dpmaif_tx_reclaim(struct eccci_dpmaif *d)
{
	unsigned long flags;
	uint16_t hw_rd, rel_cnt, i, cur;
	uint32_t sta0;

	spin_lock_irqsave(&d->tx_lock, flags);
	sta0 = readl(d->pd_ul + DPMAIF_PD_UL_CHNL_STA0(0));
	hw_rd = (uint16_t)((sta0 & 0xFFFFU) / DPMAIF_UL_DRB_WORDS);
	if (hw_rd >= DPMAIF_DRB_CNT) {
		spin_unlock_irqrestore(&d->tx_lock, flags);
		return;
	}
	d->drb_rd_idx = hw_rd;
	rel_cnt = ring_readable(d->drb_rel_idx, hw_rd, DPMAIF_DRB_CNT);
	cur = d->drb_rel_idx;

	for (i = 0; i < rel_cnt; i++) {
		struct dpmaif_drb_sw *sw = &d->drb_sw[cur];

		if (sw->is_pd && sw->skb) {
			dma_unmap_single(d->dev, sw->dma, sw->len, DMA_TO_DEVICE);
			dev_kfree_skb_any(sw->skb);
			sw->skb = NULL;
			sw->is_pd = 0;
			atomic64_inc(&d->tx_freed);
		}
		cur = ring_next(cur, 1, DPMAIF_DRB_CNT);
	}
	d->drb_rel_idx = cur;
	spin_unlock_irqrestore(&d->tx_lock, flags);
}

static int dpmaif_rx_drain(struct eccci_dpmaif *d, int budget)
{
	uint16_t hw_wr, avail, processed = 0, pit_cnt = 0, bat_cnt = 0;
	uint16_t cur_pit = d->pit_rd_idx;

	hw_wr = (uint16_t)(readl(d->ao_dl + DPMAIF_AO_DL_PIT_STA2) & 0xFFFFU);
	if (hw_wr >= DPMAIF_PIT_CNT)
		return 0;
	avail = ring_readable(cur_pit, hw_wr, DPMAIF_PIT_CNT);
	if (!avail)
		return 0;

	rmb();
	while (processed < avail && processed < budget) {
		struct dpmaif_pit_pd pit = d->pit_va[cur_pit];
		uint32_t pt = pit.hdr & 1U;

		if (pt == DES_PT_MSG) {
			d->cur_ch_id = (uint8_t)((pit.hdr >> 16) & 0xFFU);
		} else {
			uint16_t bid = (uint16_t)((pit.hdr >> 3) & 0x1FFFU);
			uint16_t data_len = (uint16_t)((pit.hdr >> 16) & 0xFFFFU);
			uint8_t c_bit = (uint8_t)((pit.hdr >> 1) & 1U);

			if (bid < DPMAIF_BAT_CNT && d->bat_sw[bid].skb) {
				struct dpmaif_bat_sw *bsw = &d->bat_sw[bid];
				struct sk_buff *skb = bsw->skb;
				uint64_t pkt_pa = ((uint64_t)(pit.addr_hi & 0xFFU) << 32) |
						  (uint64_t)pit.addr_lo;
				int64_t off = (int64_t)pkt_pa - (int64_t)bsw->dma;

				dma_unmap_single(d->dev, bsw->dma, bsw->len, DMA_FROM_DEVICE);
				bsw->skb = NULL;
				d->bat_rel_idx = ring_next(bid, 1, DPMAIF_BAT_CNT);

				if (c_bit == 0 && off >= 0 &&
				    (uint64_t)off + data_len <= bsw->len && data_len > 0) {
					uint8_t if_id = d->cur_ch_id;
					uint8_t act_if = (uint8_t)atomic_read(&d->active_if_id);
					struct net_device *ndev = NULL;

					atomic_set(&d->last_rx_ch, if_id);
					skb_reserve(skb, (int)off);
					skb_put(skb, data_len);
					skb->ip_summed = CHECKSUM_NONE;
					if ((skb->data[0] & 0xF0U) == 0x40U)
						skb->protocol = htons(ETH_P_IP);
					else if ((skb->data[0] & 0xF0U) == 0x60U)
						skb->protocol = htons(ETH_P_IPV6);
					else
						skb->protocol = htons(ETH_P_IP);

					if (if_id == act_if && d->ndev[0] &&
					    netif_running(d->ndev[0]))
						ndev = d->ndev[0];
					else if (if_id < DPMAIF_CCMNI_NUM && d->ndev[if_id] &&
						 netif_running(d->ndev[if_id]))
						ndev = d->ndev[if_id];

					if (ndev) {
						skb->dev = ndev;
						ndev->stats.rx_packets++;
						ndev->stats.rx_bytes += data_len;
						atomic64_inc(&d->rx_pkts);
						atomic64_add(data_len, &d->rx_bytes);
						netif_rx(skb);
					} else {
						atomic_set(&d->last_drop_ch, if_id);
						dev_info_ratelimited(d->dev,
								     "dpmaif rx drop: pkt_ch=%u active_if=%u len=%u\n",
								     if_id, act_if, data_len);
						dev_kfree_skb_any(skb);
						atomic64_inc(&d->rx_drops);
					}
				} else {
					dev_kfree_skb_any(skb);
					atomic64_inc(&d->rx_drops);
				}

				if (dpmaif_refill_bat(d, 1, GFP_ATOMIC) == 1)
					bat_cnt++;
			} else {
				atomic64_inc(&d->rx_drops);
			}
		}

		cur_pit = ring_next(cur_pit, 1, DPMAIF_PIT_CNT);
		d->pit_rd_idx = cur_pit;
		pit_cnt++;
		processed++;

		if (pit_cnt >= 64) {
			if (bat_cnt) {
				dpmaif_dl_bat_add(d, bat_cnt);
				bat_cnt = 0;
			}
			d->pit_rel_idx = ring_next(d->pit_rel_idx, pit_cnt, DPMAIF_PIT_CNT);
			dpmaif_dl_pit_add(d, pit_cnt);
			pit_cnt = 0;
		}
	}

	if (bat_cnt)
		dpmaif_dl_bat_add(d, bat_cnt);
	if (pit_cnt) {
		d->pit_rel_idx = ring_next(d->pit_rel_idx, pit_cnt, DPMAIF_PIT_CNT);
		dpmaif_dl_pit_add(d, pit_cnt);
	}
	if (processed > 0)
		d->last_active_jiffies = jiffies;
	return processed;
}

static void eccci_dpmaif_poll_work(struct work_struct *work)
{
	struct eccci_dpmaif *d = container_of(work, struct eccci_dpmaif, poll_work);
	uint32_t dl_isr, ul_isr, busy;

	if (d->stopping || !d->hw_started)
		return;

	/* Acknowledge any pending L2 ISR & IP_BUSY flags */
	busy = readl(d->pd_misc + DPMAIF_PD_AP_IP_BUSY);
	if (busy)
		writel(busy, d->pd_misc + DPMAIF_PD_AP_IP_BUSY);
	ul_isr = readl(d->pd_misc + DPMAIF_PD_AP_UL_L2TISAR0);
	if (ul_isr)
		writel(ul_isr, d->pd_misc + DPMAIF_PD_AP_UL_L2TISAR0);
	dl_isr = readl(d->pd_misc + DPMAIF_PD_AP_DL_L2TISAR0);
	if (dl_isr)
		writel(dl_isr, d->pd_misc + DPMAIF_PD_AP_DL_L2TISAR0);

	dpmaif_tx_reclaim(d);
	while (dpmaif_rx_drain(d, 128) >= 128 && !d->stopping)
		cond_resched();

	/* Re-unmask hardware IRQ if running in IRQ mode */
	if (d->irq_requested) {
		writel(DPMAIF_DL_INT_QDONE_MSK, d->pd_misc + DPMAIF_PD_AP_DL_L2TIMCR0);
		writel(DPMAIF_UL_INT_QDONE_MSK, d->pd_misc + DPMAIF_PD_AP_UL_L2TICR0);
	}
}

static irqreturn_t eccci_dpmaif_irq(int irq, void *data)
{
	struct eccci_dpmaif *d = data;

	atomic64_inc(&d->irq_cnt);
	/* Mask QDONE while worker drains rings */
	writel(DPMAIF_DL_INT_QDONE_MSK, d->pd_misc + DPMAIF_PD_AP_DL_L2TIMSR0);
	writel(DPMAIF_UL_INT_QDONE_MSK, d->pd_misc + DPMAIF_PD_AP_UL_L2TISR0);
	if (!d->stopping && d->wq)
		queue_work(d->wq, &d->poll_work);
	return IRQ_HANDLED;
}

static enum hrtimer_restart eccci_dpmaif_timer_fn(struct hrtimer *t)
{
	struct eccci_dpmaif *d = container_of(t, struct eccci_dpmaif, poll_timer);
	ktime_t next;

	if (d->stopping || !d->hw_started)
		return HRTIMER_NORESTART;

	if (d->wq)
		queue_work(d->wq, &d->poll_work);

	/* Fast 300 us polling during active traffic, gentle 3 ms when idle */
	if (time_before(jiffies, d->last_active_jiffies + msecs_to_jiffies(500)))
		next = ktime_set(0, 300000);
	else
		next = ktime_set(0, 3000000);

	hrtimer_forward_now(t, next);
	return HRTIMER_RESTART;
}

/* ---- Linux net_device (ccmni0..ccmni1) ---- */

static int eccci_ccmni_open(struct net_device *dev)
{
	netif_carrier_on(dev);
	netif_start_queue(dev);
	return 0;
}

static int eccci_ccmni_stop(struct net_device *dev)
{
	netif_stop_queue(dev);
	netif_carrier_off(dev);
	return 0;
}

static netdev_tx_t eccci_ccmni_xmit(struct sk_buff *skb, struct net_device *dev)
{
	struct eccci_ccmni_priv *cp = netdev_priv(dev);
	struct eccci_dpmaif *d = cp->dp;
	unsigned long flags;
	uint16_t space, idx0, idx1;
	dma_addr_t dma;
	int rc;

	if (!d || d->stopping || !d->hw_started) {
		dev_kfree_skb_any(skb);
		dev->stats.tx_dropped++;
		return NETDEV_TX_OK;
	}

	if (skb_linearize(skb)) {
		dev_kfree_skb_any(skb);
		dev->stats.tx_dropped++;
		atomic64_inc(&d->tx_drops);
		return NETDEV_TX_OK;
	}

	dpmaif_tx_reclaim(d);

	dma = dma_map_single(d->dev, skb->data, skb->len, DMA_TO_DEVICE);
	if (dma_mapping_error(d->dev, dma)) {
		dev_kfree_skb_any(skb);
		dev->stats.tx_dropped++;
		atomic64_inc(&d->tx_drops);
		return NETDEV_TX_OK;
	}

	spin_lock_irqsave(&d->tx_lock, flags);
	space = ring_writeable(d->drb_rel_idx, d->drb_wr_idx, DPMAIF_DRB_CNT);
	if (space < 2) {
		spin_unlock_irqrestore(&d->tx_lock, flags);
		dma_unmap_single(d->dev, dma, skb->len, DMA_TO_DEVICE);
		dev_kfree_skb_any(skb);
		dev->stats.tx_dropped++;
		atomic64_inc(&d->tx_drops);
		return NETDEV_TX_OK;
	}

	idx0 = d->drb_wr_idx;
	idx1 = ring_next(idx0, 1, DPMAIF_DRB_CNT);
	d->drb_wr_idx = ring_next(idx0, 2, DPMAIF_DRB_CNT);

	/* DRB 0: MSG descriptor (dtyp=1, c_bit=1, packet_len, channel_id=dynamic or cp->if_id) */
	{
		uint8_t ch = (cp->if_id == 0) ? (uint8_t)atomic_read(&d->active_if_id) : cp->if_id;

		d->drb_va[0][idx0].w0 = DES_DTYP_MSG | (1U << 2) |
					(((uint32_t)skb->len & 0xFFFFU) << 16);
		d->drb_va[0][idx0].w1 = ((uint32_t)ch << 16);
	}
	d->drb_sw[idx0].skb = NULL;
	d->drb_sw[idx0].is_pd = 0;

	/* DRB 1: PD descriptor (dtyp=0, c_bit=0, addr_ext, data_len, addr_lo) */
	d->drb_va[0][idx1].w0 = DES_DTYP_PD |
				((upper_32_bits(dma) & 0xFFU) << 8) |
				(((uint32_t)skb->len & 0xFFFFU) << 16);
	d->drb_va[0][idx1].w1 = lower_32_bits(dma);
	d->drb_sw[idx1].skb = skb;
	d->drb_sw[idx1].dma = dma;
	d->drb_sw[idx1].len = (uint16_t)skb->len;
	d->drb_sw[idx1].is_pd = 1;

	wmb();
	rc = dpmaif_ul_add_wcnt(d, 0, 2U * DPMAIF_UL_DRB_WORDS);
	spin_unlock_irqrestore(&d->tx_lock, flags);

	if (rc) {
		dev->stats.tx_errors++;
		atomic64_inc(&d->tx_drops);
	} else {
		dev->stats.tx_packets++;
		dev->stats.tx_bytes += skb->len;
		atomic64_inc(&d->tx_pkts);
		atomic64_add(skb->len, &d->tx_bytes);
		d->last_active_jiffies = jiffies;
	}
	return NETDEV_TX_OK;
}

static const struct net_device_ops eccci_ccmni_ops = {
	.ndo_open	= eccci_ccmni_open,
	.ndo_stop	= eccci_ccmni_stop,
	.ndo_start_xmit	= eccci_ccmni_xmit,
};

static void eccci_ccmni_setup(struct net_device *dev)
{
	dev->netdev_ops = &eccci_ccmni_ops;
	dev->type = ARPHRD_NONE;
	dev->flags = IFF_POINTOPOINT | IFF_NOARP;
	dev->mtu = 1500;
	dev->min_mtu = 68;
	dev->max_mtu = 3000;
	dev->hard_header_len = 0;
	dev->addr_len = 0;
	dev->tx_queue_len = 1000;
	dev->needs_free_netdev = true;
}

/* ---- DPMAIF Gen95 Hardware Init ---- */

static int dpmaif_hw_init_rings(struct eccci_dpmaif *d)
{
	uint32_t v;
	int i, added, ret;

	/* 1. Configure L2 interrupt masks & clear IP_BUSY */
	writel(0xFFFFFFFFU, d->pd_misc + DPMAIF_PD_AP_UL_L2TISAR0);
	writel(DPMAIF_AP_UL_L2INTR_EN, d->pd_misc + DPMAIF_PD_AP_UL_L2TICR0);
	writel(~DPMAIF_AP_UL_L2INTR_EN, d->pd_misc + DPMAIF_PD_AP_UL_L2TISR0);

	writel(0xFFFFFFFFU, d->pd_misc + DPMAIF_PD_AP_DL_L2TISAR0);
	writel(DPMAIF_AP_DL_L2INTR_EN, d->pd_misc + DPMAIF_PD_AP_DL_L2TIMCR0);
	writel(~DPMAIF_AP_DL_L2INTR_EN, d->pd_misc + DPMAIF_PD_AP_DL_L2TIMSR0);

	writel(0xFFFFFFFFU, d->pd_misc + DPMAIF_PD_AP_IP_BUSY);
	writel(0x00000000U, d->pd_misc + DPMAIF_PD_AP_DLUL_IP_BUSY_MASK);

	/* 2. Configure DL BAT/PIT parameters (Gen95 without frag BAT) */
	/* PKTINFO_CON0: bid_maxcnt=1 (b31:16), remain_minsz=64/16=4 (b15:8) */
	writel((1U << 16) | (4U << 8), d->ao_dl + DPMAIF_AO_DL_PKTINFO_CON0);
	/* PKTINFO_CON1: MTU = 3080 */
	writel(DPMAIF_HW_MTU_SZ, d->ao_dl + DPMAIF_AO_DL_PKTINFO_CON1);
	/* PKTINFO_CON2: pit_chknum=6 (b31:24), bat_bufsz=3584/128=28 (b16:8), rsv_len=0 */
	writel((6U << 24) | ((DPMAIF_BAT_BUF_SZ / 128U) << 8),
	       d->ao_dl + DPMAIF_AO_DL_PKTINFO_CON2);
	/* RDY_CHK_THRES: pkt_align_en(64B) | bat_chk_thres=3 (b21:16) | dl_isr_mask (b6:0) */
	v = DPMAIF_PKT_ALIGN_EN | (3U << 16) | ((~DPMAIF_AP_DL_L2INTR_EN) & 0x7FU);
	writel(v, d->ao_dl + DPMAIF_AO_DL_RDY_CHK_THRES);

	/* Set BAT base & size (keep BAT_EN=0 until initial SKBs are submitted) */
	writel(lower_32_bits(d->bat_dma), d->pd_dl + DPMAIF_PD_DL_BAT_INIT_CON0);
	writel(((upper_32_bits(d->bat_dma) & 0xFFU) << 24) | (DPMAIF_BAT_CNT & 0xFFFFU),
	       d->pd_dl + DPMAIF_PD_DL_BAT_INIT_CON1);

	/* Set PIT base, size, and PIT_EN=1 */
	writel(lower_32_bits(d->pit_dma), d->pd_dl + DPMAIF_PD_DL_PIT_INIT_CON0);
	writel(((upper_32_bits(d->pit_dma) & 0xFFU) << 24) | (DPMAIF_PIT_CNT & 0xFFFFU),
	       d->pd_dl + DPMAIF_PD_DL_PIT_INIT_CON1);
	writel(DPMAIF_PIT_EN_MSK, d->pd_dl + DPMAIF_PD_DL_PIT_INIT_CON3);

	/* Commit BAT & PIT init to hardware */
	ret = dpmaif_wait_bit_clear(d->pd_dl + DPMAIF_PD_DL_BAT_INIT,
				    DPMAIF_DL_BAT_INIT_NOT_READY, "BAT_INIT pre", d->dev);
	if (ret)
		return ret;
	writel(DPMAIF_DL_BAT_INIT_ALLSET | DPMAIF_DL_BAT_INIT_EN,
	       d->pd_dl + DPMAIF_PD_DL_BAT_INIT);
	ret = dpmaif_wait_bit_clear(d->pd_dl + DPMAIF_PD_DL_BAT_INIT,
				    DPMAIF_DL_BAT_INIT_NOT_READY, "BAT_INIT post", d->dev);
	if (ret)
		return ret;

	ret = dpmaif_wait_bit_clear(d->pd_dl + DPMAIF_PD_DL_PIT_INIT,
				    DPMAIF_DL_PIT_INIT_NOT_READY, "PIT_INIT pre", d->dev);
	if (ret)
		return ret;
	writel(DPMAIF_DL_PIT_INIT_ALLSET | DPMAIF_DL_PIT_INIT_EN,
	       d->pd_dl + DPMAIF_PD_DL_PIT_INIT);
	ret = dpmaif_wait_bit_clear(d->pd_dl + DPMAIF_PD_DL_PIT_INIT,
				    DPMAIF_DL_PIT_INIT_NOT_READY, "PIT_INIT post", d->dev);
	if (ret)
		return ret;

	/* Pre-allocate 1023 RX SKBs and hand them to BAT, then enable DL BAT queue */
	added = dpmaif_refill_bat(d, DPMAIF_BAT_CNT - 1U, GFP_KERNEL);
	if (added <= 0)
		return -ENOMEM;
	ret = dpmaif_dl_bat_add(d, (uint16_t)added);
	if (ret)
		return ret;

	v = readl(d->pd_dl + DPMAIF_PD_DL_BAT_INIT_CON1) | DPMAIF_BAT_EN_MSK;
	writel(v, d->pd_dl + DPMAIF_PD_DL_BAT_INIT_CON1);
	ret = dpmaif_wait_bit_clear(d->pd_dl + DPMAIF_PD_DL_BAT_INIT,
				    DPMAIF_DL_BAT_INIT_NOT_READY, "BAT_EN pre", d->dev);
	if (ret)
		return ret;
	writel(DPMAIF_DL_BAT_INIT_EN, d->pd_dl + DPMAIF_PD_DL_BAT_INIT);
	ret = dpmaif_wait_bit_clear(d->pd_dl + DPMAIF_PD_DL_BAT_INIT,
				    DPMAIF_DL_BAT_INIT_NOT_READY, "BAT_EN post", d->dev);
	if (ret)
		return ret;

	/* 3. Configure UL DRB rings for Q0..Q3 */
	v = 0;
	for (i = 0; i < DPMAIF_TXQ_NUM; i++) {
		writel(lower_32_bits(d->drb_dma[i]), d->pd_ul + DPMAIF_PD_UL_CHNL_CON0(i));
		writel(((upper_32_bits(d->drb_dma[i]) & 0xFFU) << 24) |
		       ((DPMAIF_DRB_CNT * DPMAIF_UL_DRB_WORDS) & 0xFFFFU),
		       d->pd_ul + DPMAIF_PD_UL_CHNL_CON1(i));
		v |= BIT(i) | BIT(i + 8);
	}
	writel(v, d->pd_ul + DPMAIF_PD_UL_CHNL_ARB0);
	wmb();

	dev_info(d->dev,
		 "DPMAIF Gen95 HW ready: BAT=%d/%u (@0x%llx) PIT=%u (@0x%llx) UL_DRB0=%u (@0x%llx)\n",
		 added, DPMAIF_BAT_CNT, (unsigned long long)d->bat_dma,
		 DPMAIF_PIT_CNT, (unsigned long long)d->pit_dma,
		 DPMAIF_DRB_CNT, (unsigned long long)d->drb_dma[0]);
	return 0;
}

int eccci_dpmaif_init(struct eccci_priv *priv)
{
	struct eccci_dpmaif *d;
	int i, ret;

	if (!md_dpmaif_net || priv->dpmaif)
		return 0;

	ret = dma_coerce_mask_and_coherent(priv->dev, DMA_BIT_MASK(36));
	if (ret)
		dev_warn(priv->dev, "dpmaif dma_coerce_mask(36) failed: %d\n", ret);

	d = kzalloc(sizeof(*d), GFP_KERNEL);
	if (!d)
		return -ENOMEM;

	d->priv = priv;
	d->dev = priv->dev;
	d->irq = priv->irq_dpmaif;
	atomic_set(&d->active_if_id, 0);
	atomic_set(&d->last_rx_ch, -1);
	atomic_set(&d->last_drop_ch, -1);
	spin_lock_init(&d->tx_lock);
	INIT_WORK(&d->poll_work, eccci_dpmaif_poll_work);
	d->last_active_jiffies = jiffies;

	d->ao_ul = ioremap(DPMAIF_AO_UL_PHYS, DPMAIF_REG_WIN_SZ);
	d->ao_dl = ioremap(DPMAIF_AO_DL_PHYS, DPMAIF_REG_WIN_SZ);
	d->pd_ul = ioremap(DPMAIF_PD_UL_PHYS, DPMAIF_REG_WIN_SZ);
	d->pd_dl = ioremap(DPMAIF_PD_DL_PHYS, DPMAIF_REG_WIN_SZ);
	d->pd_misc = ioremap(DPMAIF_PD_MISC_PHYS, DPMAIF_REG_WIN_SZ);
	if (!d->ao_ul || !d->ao_dl || !d->pd_ul || !d->pd_dl || !d->pd_misc) {
		ret = -ENOMEM;
		goto err_unmap;
	}

	d->pit_va = dma_alloc_coherent(d->dev, DPMAIF_PIT_CNT * sizeof(struct dpmaif_pit_pd),
				       &d->pit_dma, GFP_KERNEL);
	d->bat_va = dma_alloc_coherent(d->dev, DPMAIF_BAT_CNT * sizeof(struct dpmaif_bat_entry),
				       &d->bat_dma, GFP_KERNEL);
	d->bat_sw = kcalloc(DPMAIF_BAT_CNT, sizeof(*d->bat_sw), GFP_KERNEL);
	d->drb_sw = kcalloc(DPMAIF_DRB_CNT, sizeof(*d->drb_sw), GFP_KERNEL);
	if (!d->pit_va || !d->bat_va || !d->bat_sw || !d->drb_sw) {
		ret = -ENOMEM;
		goto err_free;
	}
	for (i = 0; i < DPMAIF_TXQ_NUM; i++) {
		d->drb_va[i] = dma_alloc_coherent(d->dev,
						  DPMAIF_DRB_CNT * sizeof(struct dpmaif_drb_entry),
						  &d->drb_dma[i], GFP_KERNEL);
		if (!d->drb_va[i]) {
			ret = -ENOMEM;
			goto err_free;
		}
	}

	d->wq = alloc_ordered_workqueue("mtk_dpmaif_wq", WQ_HIGHPRI | WQ_MEM_RECLAIM);
	if (!d->wq) {
		ret = -ENOMEM;
		goto err_free;
	}

	ret = dpmaif_hw_init_rings(d);
	if (ret)
		goto err_wq;

	for (i = 0; i < DPMAIF_CCMNI_NUM; i++) {
		struct net_device *ndev;
		struct eccci_ccmni_priv *cp;

		ndev = alloc_netdev(sizeof(*cp), "ccmni%d", NET_NAME_ENUM, eccci_ccmni_setup);
		if (!ndev) {
			ret = -ENOMEM;
			goto err_net;
		}
		SET_NETDEV_DEV(ndev, d->dev);
		cp = netdev_priv(ndev);
		cp->dp = d;
		cp->if_id = (uint8_t)i;
		ret = register_netdev(ndev);
		if (ret) {
			free_netdev(ndev);
			goto err_net;
		}
		d->ndev[i] = ndev;
	}

	d->hw_started = true;
	priv->dpmaif = d;

	if (d->irq > 0) {
		ret = request_irq(d->irq, eccci_dpmaif_irq, IRQF_TRIGGER_HIGH,
				  "mtk-eccci-dpmaif", d);
		if (ret == 0) {
			d->irq_requested = true;
			dev_info(d->dev, "DPMAIF netdevs ccmni0..%u active (IRQ %d)\n",
				 DPMAIF_CCMNI_NUM - 1U, d->irq);
			return 0;
		}
		dev_warn(d->dev, "DPMAIF request_irq(%d) failed (%d), falling back to hrtimer\n",
			 d->irq, ret);
	}

#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 15, 0)
	hrtimer_setup(&d->poll_timer, eccci_dpmaif_timer_fn, CLOCK_MONOTONIC, HRTIMER_MODE_REL);
#else
	hrtimer_init(&d->poll_timer, CLOCK_MONOTONIC, HRTIMER_MODE_REL);
	d->poll_timer.function = eccci_dpmaif_timer_fn;
#endif
	hrtimer_start(&d->poll_timer, ktime_set(0, 3000000), HRTIMER_MODE_REL);
	dev_info(d->dev, "DPMAIF netdevs ccmni0..%u active (adaptive hrtimer mode)\n",
		 DPMAIF_CCMNI_NUM - 1U);
	return 0;

err_net:
	for (i = 0; i < DPMAIF_CCMNI_NUM; i++) {
		if (d->ndev[i]) {
			unregister_netdev(d->ndev[i]);
			d->ndev[i] = NULL;
		}
	}
err_wq:
	if (d->wq)
		destroy_workqueue(d->wq);
err_free:
	for (i = 0; i < DPMAIF_BAT_CNT && d->bat_sw; i++) {
		if (d->bat_sw[i].skb) {
			dma_unmap_single(d->dev, d->bat_sw[i].dma, d->bat_sw[i].len, DMA_FROM_DEVICE);
			dev_kfree_skb_any(d->bat_sw[i].skb);
		}
	}
	for (i = 0; i < DPMAIF_TXQ_NUM; i++) {
		if (d->drb_va[i])
			dma_free_coherent(d->dev, DPMAIF_DRB_CNT * sizeof(struct dpmaif_drb_entry),
					  d->drb_va[i], d->drb_dma[i]);
	}
	kfree(d->drb_sw);
	kfree(d->bat_sw);
	if (d->bat_va)
		dma_free_coherent(d->dev, DPMAIF_BAT_CNT * sizeof(struct dpmaif_bat_entry),
				  d->bat_va, d->bat_dma);
	if (d->pit_va)
		dma_free_coherent(d->dev, DPMAIF_PIT_CNT * sizeof(struct dpmaif_pit_pd),
				  d->pit_va, d->pit_dma);
err_unmap:
	if (d->pd_misc)
		iounmap(d->pd_misc);
	if (d->pd_dl)
		iounmap(d->pd_dl);
	if (d->pd_ul)
		iounmap(d->pd_ul);
	if (d->ao_dl)
		iounmap(d->ao_dl);
	if (d->ao_ul)
		iounmap(d->ao_ul);
	kfree(d);
	return ret;
}

void eccci_dpmaif_exit(struct eccci_priv *priv)
{
	struct eccci_dpmaif *d = priv->dpmaif;
	int i;

	if (!d)
		return;
	priv->dpmaif = NULL;
	d->stopping = true;
	d->hw_started = false;

	if (d->irq_requested) {
		free_irq(d->irq, d);
		d->irq_requested = false;
	} else {
		hrtimer_cancel(&d->poll_timer);
	}
	if (d->wq) {
		cancel_work_sync(&d->poll_work);
		destroy_workqueue(d->wq);
	}
	/* Disable UL arb & DL BAT */
	if (d->pd_ul)
		writel(0, d->pd_ul + DPMAIF_PD_UL_CHNL_ARB0);

	for (i = 0; i < DPMAIF_CCMNI_NUM; i++) {
		if (d->ndev[i]) {
			unregister_netdev(d->ndev[i]);
			d->ndev[i] = NULL;
		}
	}
	for (i = 0; i < DPMAIF_DRB_CNT && d->drb_sw; i++) {
		if (d->drb_sw[i].is_pd && d->drb_sw[i].skb) {
			dma_unmap_single(d->dev, d->drb_sw[i].dma, d->drb_sw[i].len, DMA_TO_DEVICE);
			dev_kfree_skb_any(d->drb_sw[i].skb);
		}
	}
	for (i = 0; i < DPMAIF_BAT_CNT && d->bat_sw; i++) {
		if (d->bat_sw[i].skb) {
			dma_unmap_single(d->dev, d->bat_sw[i].dma, d->bat_sw[i].len, DMA_FROM_DEVICE);
			dev_kfree_skb_any(d->bat_sw[i].skb);
		}
	}
	for (i = 0; i < DPMAIF_TXQ_NUM; i++) {
		if (d->drb_va[i])
			dma_free_coherent(d->dev, DPMAIF_DRB_CNT * sizeof(struct dpmaif_drb_entry),
					  d->drb_va[i], d->drb_dma[i]);
	}
	kfree(d->drb_sw);
	kfree(d->bat_sw);
	if (d->bat_va)
		dma_free_coherent(d->dev, DPMAIF_BAT_CNT * sizeof(struct dpmaif_bat_entry),
				  d->bat_va, d->bat_dma);
	if (d->pit_va)
		dma_free_coherent(d->dev, DPMAIF_PIT_CNT * sizeof(struct dpmaif_pit_pd),
				  d->pit_va, d->pit_dma);
	if (d->pd_misc)
		iounmap(d->pd_misc);
	if (d->pd_dl)
		iounmap(d->pd_dl);
	if (d->pd_ul)
		iounmap(d->pd_ul);
	if (d->ao_dl)
		iounmap(d->ao_dl);
	if (d->ao_ul)
		iounmap(d->ao_ul);
	kfree(d);
}

int eccci_dpmaif_set_if_id(struct eccci_priv *priv, uint8_t if_id)
{
	struct eccci_dpmaif *d = priv ? priv->dpmaif : NULL;

	if (!d)
		return -ENODEV;
	if (if_id > 20U || if_id == 8U)
		return -EINVAL;
	atomic_set(&d->active_if_id, (int)if_id);
	dev_info(d->dev, "dpmaif ccmni0 active_if_id -> %u\n", if_id);
	return 0;
}

uint8_t eccci_dpmaif_get_if_id(struct eccci_priv *priv)
{
	struct eccci_dpmaif *d = priv ? priv->dpmaif : NULL;

	if (!d)
		return 0;
	return (uint8_t)atomic_read(&d->active_if_id);
}

int eccci_dpmaif_dump_ro(struct seq_file *m, struct eccci_priv *priv)
{
	struct eccci_dpmaif *d = priv->dpmaif;

	if (!d) {
		seq_puts(m, "dpmaif_net: disabled\n");
		return 0;
	}
	seq_printf(m, "hw_started: %s mode=%s (irq=%d cnt=%lld) active_if_id=%d last_rx_ch=%d last_drop_ch=%d\n",
		   d->hw_started ? "true" : "false",
		   d->irq_requested ? "irq" : "hrtimer",
		   d->irq, (long long)atomic64_read(&d->irq_cnt),
		   atomic_read(&d->active_if_id),
		   atomic_read(&d->last_rx_ch),
		   atomic_read(&d->last_drop_ch));
	seq_printf(m, "rx: pkts=%lld bytes=%lld drops=%lld pit_rd=%u pit_hw_wr=%u bat_wr=%u bat_hw_rd=%u\n",
		   (long long)atomic64_read(&d->rx_pkts),
		   (long long)atomic64_read(&d->rx_bytes),
		   (long long)atomic64_read(&d->rx_drops),
		   d->pit_rd_idx,
		   readl(d->ao_dl + DPMAIF_AO_DL_PIT_STA2) & 0xFFFFU,
		   d->bat_wr_idx,
		   (readl(d->ao_dl + DPMAIF_AO_DL_BAT_STA2) >> 16) & 0xFFFFU);
	seq_printf(m, "tx: pkts=%lld bytes=%lld drops=%lld freed=%lld drb_wr=%u drb_rel=%u ul_sta0=0x%08x\n",
		   (long long)atomic64_read(&d->tx_pkts),
		   (long long)atomic64_read(&d->tx_bytes),
		   (long long)atomic64_read(&d->tx_drops),
		   (long long)atomic64_read(&d->tx_freed),
		   d->drb_wr_idx, d->drb_rel_idx,
		   readl(d->pd_ul + DPMAIF_PD_UL_CHNL_STA0(0)));
	seq_printf(m, "isr: ul_l2=0x%08x dl_l2=0x%08x ip_busy=0x%08x ul_dbg2=0x%08x dl_dbg1=0x%08x\n",
		   readl(d->pd_misc + DPMAIF_PD_AP_UL_L2TISAR0),
		   readl(d->pd_misc + DPMAIF_PD_AP_DL_L2TISAR0),
		   readl(d->pd_misc + DPMAIF_PD_AP_IP_BUSY),
		   readl(d->pd_ul + DPMAIF_PD_UL_DBG_STA2),
		   readl(d->pd_dl + DPMAIF_PD_DL_DBG_STA1));
	return 0;
}
