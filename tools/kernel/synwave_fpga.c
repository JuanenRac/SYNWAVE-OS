// SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-or-later
/*
 * SYNWAVE - tools/kernel/synwave_fpga.c
 * Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
 *
 * PCIe driver of the signal FPGA: maps BAR0, keeps the DMA rings and buffers, hands whole frames to the mailboxes and
 * writes the heartbeat it is given. It decides nothing about transmitting. Tried only against the emulated device of
 * tests/fpga_emulator; never on hardware.
 */
#include <linux/delay.h>
#include <linux/dma-mapping.h>
#include <linux/fs.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/kref.h>
#include <linux/miscdevice.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/pci.h>
#include <linux/poll.h>
#include <linux/random.h>
#include <linux/rwsem.h>
#include <linux/slab.h>
#include <linux/uaccess.h>
#include <linux/workqueue.h>

#include "synwave_fpga_map.h"
#include "synwave_fpga_uapi.h"

#define SWV_NAME		"synwave_fpga"
#define SWV_POLL_MS		100	/* a lost interrupt is seen this late at most */
#define SWV_MAILBOX_MS		100
#define SWV_LOAD_MS		10000

struct swv_channel {
	__le32 *ring;		/* SWV_RING_MAX descriptors */
	dma_addr_t ring_dma;
	void *buf;
	dma_addr_t buf_dma;
	size_t buf_bytes;
	u32 slot_bytes;
	u32 size;		/* descriptors in use, 0 while closed */
	u32 producer;
	u32 slot_of[SWV_RING_MAX];
};

struct swv_dev {
	struct kref ref;
	struct pci_dev *pdev;
	struct miscdevice misc;
	void __iomem *bar;
	struct rw_semaphore alive;	/* read while the device is used, write to take it away */
	bool dead;			/* removed or link down: every call answers ENODEV */
	bool removed;
	struct mutex lock;		/* channels, mailboxes and loading; the heartbeat takes none */
	struct swv_channel ch[SWV_CHANNELS];
	struct address_space *mapping;
	unsigned long opened;
	bool loading;
	wait_queue_head_t wait;
	u32 wakes;		/* counts collected interrupts, so a sleeper sees a new one */
	spinlock_t event_lock;
	u32 events;
	u32 event_channels;
	int irq;
	struct delayed_work watch;
};

static u32 rd(struct swv_dev *s, u32 offset)
{
	return ioread32(s->bar + offset);
}

static void wr(struct swv_dev *s, u32 offset, u32 value)
{
	iowrite32(value, s->bar + offset);
}

static u32 ch_reg(unsigned int c, u32 reg)
{
	return SWV_CH_BASE + SWV_CH_STRIDE * c + reg;
}

static bool ch_exists(u32 c)
{
	return c < SWV_FM_CHANNELS || (c >= SWV_DAB_FIRST && c < SWV_CHANNELS);
}

static bool ch_is_fm(u32 c)
{
	return c < SWV_FM_CHANNELS;
}

/* A removed or silent link reads all ones: the identity is the cheapest thing to compare. */
static bool swv_link_ok(struct swv_dev *s)
{
	if (READ_ONCE(s->dead))
		return false;
	if (rd(s, SWV_REG_ID) == SWV_ID_MAGIC)
		return true;
	WRITE_ONCE(s->dead, true);
	dev_crit(&s->pdev->dev, "link down\n");
	wake_up_all(&s->wait);
	return false;
}

static int swv_get(struct swv_dev *s)
{
	down_read(&s->alive);
	if (swv_link_ok(s))
		return 0;
	up_read(&s->alive);
	return -ENODEV;
}

static void swv_put(struct swv_dev *s)
{
	up_read(&s->alive);
}

/* Reads and clears the causes. Called from the interrupt thread and from the watch, with the device present. */
static bool swv_collect(struct swv_dev *s)
{
	u32 status = rd(s, SWV_REG_IRQ_STATUS);
	u32 channels;

	if (status == ~0U) {
		swv_link_ok(s);
		return true;
	}
	status &= SWV_IRQ_ALL;
	if (!status)
		return false;
	channels = rd(s, SWV_REG_IRQ_CHANNELS);
	wr(s, SWV_REG_IRQ_CHANNELS, channels);
	wr(s, SWV_REG_IRQ_STATUS, status);
	spin_lock(&s->event_lock);
	s->events |= status;
	s->event_channels |= channels;
	s->wakes++;
	spin_unlock(&s->event_lock);
	wake_up_all(&s->wait);
	return true;
}

static irqreturn_t swv_irq(int irq, void *data)
{
	return swv_collect(data) ? IRQ_HANDLED : IRQ_NONE;
}

static void swv_watch(struct work_struct *work)
{
	struct swv_dev *s = container_of(work, struct swv_dev, watch.work);

	down_read(&s->alive);
	if (swv_link_ok(s)) {
		swv_collect(s);
		schedule_delayed_work(&s->watch, msecs_to_jiffies(SWV_POLL_MS));
	}
	up_read(&s->alive);
}

static void swv_free_buffers(struct swv_dev *s)
{
	struct device *dev = &s->pdev->dev;
	unsigned int c;

	for (c = 0; c < SWV_CHANNELS; c++) {
		struct swv_channel *ch = &s->ch[c];

		if (ch->ring)
			dma_free_coherent(dev, SWV_RING_MAX * SWV_DESC_BYTES, ch->ring, ch->ring_dma);
		if (ch->buf)
			dma_free_coherent(dev, ch->buf_bytes, ch->buf, ch->buf_dma);
		ch->ring = NULL;
		ch->buf = NULL;
	}
}

static void swv_release_dev(struct kref *ref)
{
	struct swv_dev *s = container_of(ref, struct swv_dev, ref);

	pci_dev_put(s->pdev);
	kfree(s);
}

static void swv_stop_channel(struct swv_dev *s, unsigned int c)
{
	wr(s, ch_reg(c, SWV_CH_CTRL), SWV_CTRL_FLUSH);
	rd(s, ch_reg(c, SWV_CH_STATE));
	s->ch[c].size = 0;
	s->ch[c].producer = 0;
}

static void swv_stop_all(struct swv_dev *s)
{
	unsigned int c;

	for (c = 0; c < SWV_CHANNELS; c++)
		if (ch_exists(c))
			swv_stop_channel(s, c);
}

/* Mailboxes: called with s->lock held. The TX buffer is padded to a whole word. */
static int swv_send(struct swv_dev *s, const u8 *frame, u32 len)
{
	u32 i, word;

	if (rd(s, SWV_MBOX_TX + SWV_MBOX_DOORBELL))
		return -EAGAIN;
	for (i = 0; i < len; i += 4) {
		word = 0;
		memcpy(&word, frame + i, min(len - i, 4U));
		wr(s, SWV_MBOX_TX + i, le32_to_cpu((__force __le32)word));
	}
	wr(s, SWV_MBOX_TX + SWV_MBOX_LENGTH, len);
	wr(s, SWV_MBOX_TX + SWV_MBOX_DOORBELL, 1);
	return 0;
}

static ssize_t swv_write(struct file *file, const char __user *from, size_t len, loff_t *off)
{
	struct swv_dev *s = file->private_data;
	unsigned long end = jiffies + msecs_to_jiffies(SWV_MAILBOX_MS);
	int err;
	u8 *frame;

	if (len < SWV_FRAME_MIN || len > SWV_FRAME_MAX)
		return -EINVAL;
	frame = memdup_user(from, len);
	if (IS_ERR(frame))
		return PTR_ERR(frame);
	for (;;) {
		err = swv_get(s);
		if (err)
			break;
		mutex_lock(&s->lock);
		err = swv_send(s, frame, len);
		mutex_unlock(&s->lock);
		swv_put(s);
		if (err != -EAGAIN || (file->f_flags & O_NONBLOCK))
			break;
		if (time_after(jiffies, end)) {
			err = -ETIMEDOUT;
			break;
		}
		if (msleep_interruptible(1)) {
			err = -ERESTARTSYS;
			break;
		}
	}
	kfree(frame);
	return err ? err : len;
}

static int swv_receive(struct swv_dev *s, u8 *frame, size_t room, u32 *len)
{
	u32 i, n, word;

	if (!rd(s, SWV_MBOX_RX + SWV_MBOX_DOORBELL))
		return -EAGAIN;
	n = rd(s, SWV_MBOX_RX + SWV_MBOX_LENGTH);
	if (n < SWV_FRAME_MIN || n > SWV_FRAME_MAX) {
		wr(s, SWV_MBOX_RX + SWV_MBOX_DOORBELL, 0);
		return -EPROTO;
	}
	if (n > room)
		return -EMSGSIZE;
	for (i = 0; i < n; i += 4) {
		word = (__force u32)cpu_to_le32(rd(s, SWV_MBOX_RX + i));
		memcpy(frame + i, &word, min(n - i, 4U));
	}
	wr(s, SWV_MBOX_RX + SWV_MBOX_DOORBELL, 0);
	*len = n;
	return 0;
}

static ssize_t swv_read(struct file *file, char __user *to, size_t len, loff_t *off)
{
	struct swv_dev *s = file->private_data;
	u32 got = 0, seen;
	int err;
	u8 *frame;

	frame = kmalloc(SWV_FRAME_MAX, GFP_KERNEL);
	if (!frame)
		return -ENOMEM;
	for (;;) {
		seen = READ_ONCE(s->wakes);
		err = swv_get(s);
		if (err)
			break;
		mutex_lock(&s->lock);
		err = swv_receive(s, frame, len, &got);
		mutex_unlock(&s->lock);
		swv_put(s);
		if (err != -EAGAIN || (file->f_flags & O_NONBLOCK))
			break;
		if (wait_event_interruptible_timeout(s->wait, READ_ONCE(s->dead) || READ_ONCE(s->wakes) != seen,
						     msecs_to_jiffies(10)) < 0) {
			err = -ERESTARTSYS;
			break;
		}
	}
	if (!err && copy_to_user(to, frame, got))
		err = -EFAULT;
	kfree(frame);
	/* got is unsigned: without the casts a negative err would be returned as a large positive count. */
	return err ? (ssize_t)err : (ssize_t)got;
}

static __poll_t swv_poll(struct file *file, poll_table *table)
{
	struct swv_dev *s = file->private_data;
	__poll_t mask = 0;

	poll_wait(file, &s->wait, table);
	if (swv_get(s))
		return EPOLLERR | EPOLLHUP;
	if (rd(s, SWV_MBOX_RX + SWV_MBOX_DOORBELL))
		mask |= EPOLLIN | EPOLLRDNORM;
	if (!rd(s, SWV_MBOX_TX + SWV_MBOX_DOORBELL))
		mask |= EPOLLOUT | EPOLLWRNORM;
	if (READ_ONCE(s->events))
		mask |= EPOLLPRI;
	swv_put(s);
	return mask;
}

static int swv_mmap(struct file *file, struct vm_area_struct *vma)
{
	struct swv_dev *s = file->private_data;
	unsigned long stride = SWV_MMAP_STRIDE >> PAGE_SHIFT;
	unsigned long c = vma->vm_pgoff / stride;
	int err;

	if (vma->vm_pgoff % stride || c >= SWV_CHANNELS || !ch_exists(c))
		return -EINVAL;
	err = swv_get(s);
	if (err)
		return err;
	if (vma->vm_end - vma->vm_start > s->ch[c].buf_bytes) {
		err = -EINVAL;
	} else {
		vma->vm_pgoff = 0;
		err = dma_mmap_coherent(&s->pdev->dev, vma, s->ch[c].buf, s->ch[c].buf_dma, s->ch[c].buf_bytes);
	}
	swv_put(s);
	return err;
}

/* The calls below run with the device present and s->lock held. */
static int swv_ch_open_locked(struct swv_dev *s, const struct swv_ch_open *a)
{
	struct swv_channel *ch;

	if (a->reserved || a->channel >= SWV_CHANNELS || !ch_exists(a->channel) || a->ring_size < SWV_RING_MIN ||
	    a->ring_size > SWV_RING_MAX || (a->ring_size & (a->ring_size - 1)) || a->low_level >= a->ring_size)
		return -EINVAL;
	ch = &s->ch[a->channel];
	if (s->loading || ch->size)
		return -EBUSY;
	swv_stop_channel(s, a->channel);
	memset(ch->ring, 0, SWV_RING_MAX * SWV_DESC_BYTES);
	ch->size = a->ring_size;
	wr(s, ch_reg(a->channel, SWV_CH_RING_LO), lower_32_bits(ch->ring_dma));
	wr(s, ch_reg(a->channel, SWV_CH_RING_HI), upper_32_bits(ch->ring_dma));
	wr(s, ch_reg(a->channel, SWV_CH_RING_SIZE), a->ring_size);
	wr(s, ch_reg(a->channel, SWV_CH_LOW_LEVEL), a->low_level);
	wr(s, ch_reg(a->channel, SWV_CH_CTRL), SWV_CTRL_ENABLE);
	return 0;
}

static int swv_ch_queue_locked(struct swv_dev *s, const struct swv_ch_queue *a)
{
	struct swv_channel *ch;
	u32 consumer, held, i, pos;
	u64 busy = 0;
	u8 format;

	BUILD_BUG_ON(SWV_RING_MAX > 64);
	BUILD_BUG_ON(sizeof(struct swv_queue_item) != 32);
	if (a->channel >= SWV_CHANNELS || !ch_exists(a->channel) || !a->count || a->count > SWV_QUEUE_MAX)
		return -EINVAL;
	ch = &s->ch[a->channel];
	if (!ch->size)
		return -EBADFD;
	consumer = rd(s, ch_reg(a->channel, SWV_CH_CONSUMER));
	held = ch->producer - consumer;
	if (held > ch->size)
		return -EIO;
	/* The buffers of the descriptors the device has not taken yet are still its own. */
	for (i = 0; i < held; i++)
		busy |= 1ULL << ch->slot_of[(consumer + i) & (ch->size - 1)];
	format = ch_is_fm(a->channel) ? SWV_FORMAT_FM : SWV_FORMAT_DAB;
	for (i = 0; i < a->count; i++) {
		const struct swv_queue_item *q = &a->items[i];

		if (q->slot >= SWV_RING_MAX || q->format != format || q->reserved0 || q->reserved1 ||
		    (q->flags & ~SWV_FLAG_ALL))
			return -EINVAL;
		if (format == SWV_FORMAT_FM ? q->length != SWV_FM_BLOCK_BYTES :
		    (q->length < SWV_DAB_MIN_BYTES || q->length > SWV_DAB_MAX_BYTES))
			return -EINVAL;
		if (busy & (1ULL << q->slot))
			return -EINVAL;
		busy |= 1ULL << q->slot;
	}
	if (held + a->count > ch->size)
		return -EAGAIN;
	for (i = 0; i < a->count; i++) {
		const struct swv_queue_item *q = &a->items[i];
		dma_addr_t addr = ch->buf_dma + (dma_addr_t)q->slot * ch->slot_bytes;
		__le32 *d;

		pos = (ch->producer + i) & (ch->size - 1);
		d = ch->ring + pos * (SWV_DESC_BYTES / 4);
		d[0] = cpu_to_le32(lower_32_bits(addr));
		d[1] = cpu_to_le32(upper_32_bits(addr));
		d[2] = cpu_to_le32(q->length);
		d[3] = cpu_to_le32(a->channel | (u32)q->format << 8 | (u32)q->flags << 16);
		d[4] = cpu_to_le32(q->sequence);
		d[5] = cpu_to_le32(q->generation);
		d[6] = cpu_to_le32(lower_32_bits(q->emit_time));
		d[7] = cpu_to_le32(upper_32_bits(q->emit_time));
		ch->slot_of[pos] = q->slot;
	}
	ch->producer += a->count;
	dma_wmb();	/* data, then descriptors, then the producer count */
	wr(s, ch_reg(a->channel, SWV_CH_PRODUCER), ch->producer);
	return 0;
}

static int swv_ch_stop_locked(struct swv_dev *s, const struct swv_ch_stop *a)
{
	if (a->channel >= SWV_CHANNELS || !ch_exists(a->channel) || a->flush > 1)
		return -EINVAL;
	if (a->flush)
		swv_stop_channel(s, a->channel);
	else if (s->ch[a->channel].size)
		wr(s, ch_reg(a->channel, SWV_CH_CTRL), SWV_CTRL_ENABLE | SWV_CTRL_DRAIN);
	return 0;
}

static int swv_ch_status_locked(struct swv_dev *s, struct swv_ch_status *a)
{
	u32 c = a->channel;
	u32 state;

	if (c >= SWV_CHANNELS || !ch_exists(c))
		return -EINVAL;
	state = rd(s, ch_reg(c, SWV_CH_STATE));
	a->state = state & 0xff;
	a->cause = (state >> 8) & 0xff;
	a->producer = rd(s, ch_reg(c, SWV_CH_PRODUCER));
	a->consumer = rd(s, ch_reg(c, SWV_CH_CONSUMER));
	a->generation = rd(s, ch_reg(c, SWV_CH_GENERATION));
	a->level = rd(s, ch_reg(c, SWV_CH_LEVEL));
	a->low_level = rd(s, ch_reg(c, SWV_CH_LOW_LEVEL));
	a->cnt_empty = rd(s, ch_reg(c, SWV_CH_CNT_EMPTY));
	a->cnt_late = rd(s, ch_reg(c, SWV_CH_CNT_LATE));
	a->cnt_generation = rd(s, ch_reg(c, SWV_CH_CNT_GENERATION));
	a->cnt_error = rd(s, ch_reg(c, SWV_CH_CNT_ERROR));
	a->last_sequence = rd(s, ch_reg(c, SWV_CH_LAST_SEQUENCE));
	a->cnt_played = rd(s, ch_reg(c, SWV_CH_CNT_PLAYED));
	return 0;
}

/* The identity of the configuration is written once after each one: nothing changes it until the next. */
static int swv_boot_id(struct swv_dev *s)
{
	u32 lo = rd(s, SWV_REG_BOOT_LO), hi = rd(s, SWV_REG_BOOT_HI);

	if (lo || hi)
		return 0;
	do {
		get_random_bytes(&lo, sizeof(lo));
		get_random_bytes(&hi, sizeof(hi));
	} while (!lo && !hi);
	wr(s, SWV_REG_BOOT_LO, lo);
	wr(s, SWV_REG_BOOT_HI, hi);
	return rd(s, SWV_REG_BOOT_LO) == lo && rd(s, SWV_REG_BOOT_HI) == hi ? 0 : -EIO;
}

static int swv_load_begin_locked(struct swv_dev *s, const struct swv_load_begin *a)
{
	u32 status = rd(s, SWV_REG_STATUS);
	unsigned int c;

	if (!a->length || (a->length & 3) || a->length > SWV_LOAD_MAX_BYTES)
		return -EINVAL;
	if (s->loading)
		return -EBUSY;
	/* Never with RF not inhibited or a channel open. */
	if ((status & SWV_STATUS_ARMED) || !(status & SWV_STATUS_MUTED))
		return -EPERM;
	for (c = 0; c < SWV_CHANNELS; c++)
		if (s->ch[c].size)
			return -EBUSY;
	wr(s, SWV_REG_LOAD_LENGTH, a->length);
	wr(s, SWV_REG_LOAD_CRC, a->crc32c);
	wr(s, SWV_REG_LOAD_CTRL, SWV_LOAD_CTRL_START);
	if ((rd(s, SWV_REG_LOAD_STATUS) & 0xff) != SWV_LOAD_RECEIVING)
		return -EIO;
	s->loading = true;
	return 0;
}

static int swv_load_words_locked(struct swv_dev *s, const u32 *words, u32 count)
{
	unsigned long end = jiffies + msecs_to_jiffies(SWV_LOAD_MS);
	u32 room, i = 0;

	if (!s->loading)
		return -EBADFD;
	while (i < count) {
		if ((rd(s, SWV_REG_LOAD_STATUS) & 0xff) != SWV_LOAD_RECEIVING)
			return -EIO;
		room = rd(s, SWV_REG_LOAD_FREE) / 4;
		if (!room) {
			if (time_after(jiffies, end))
				return -ETIMEDOUT;
			usleep_range(100, 500);
			continue;
		}
		for (room = min(room, count - i); room; room--, i++)
			wr(s, SWV_REG_LOAD_DATA, le32_to_cpu((__force __le32)words[i]));
		cond_resched();
	}
	return 0;
}

static void swv_load_abort_locked(struct swv_dev *s)
{
	if (s->loading)
		wr(s, SWV_REG_LOAD_CTRL, SWV_LOAD_CTRL_ABORT);
	s->loading = false;
}

static int swv_load_end_locked(struct swv_dev *s, struct swv_load_status *a)
{
	unsigned long end = jiffies + msecs_to_jiffies(SWV_LOAD_MS);
	u32 status;
	int err = 0;

	if (!s->loading)
		return -EBADFD;
	for (;;) {
		status = rd(s, SWV_REG_LOAD_STATUS);
		if ((status & 0xff) != SWV_LOAD_CHECKING)
			break;
		if (time_after(jiffies, end))
			return -ETIMEDOUT;
		msleep(5);
	}
	a->state = status & 0xff;
	a->cause = (status >> 8) & 0xff;
	a->received = rd(s, SWV_REG_LOAD_COUNT);
	if (a->state == SWV_LOAD_DONE) {
		/* A new configuration: check it again and give it its identity. */
		if (rd(s, SWV_REG_ID) != SWV_ID_MAGIC || rd(s, SWV_REG_ABI) != SWV_ABI_VERSION) {
			WRITE_ONCE(s->dead, true);
			return -ENODEV;
		}
		err = swv_boot_id(s);
		wr(s, SWV_REG_IRQ_MASK, SWV_IRQ_ALL);
	} else {
		wr(s, SWV_REG_LOAD_CTRL, SWV_LOAD_CTRL_ABORT);
	}
	a->build_id = rd(s, SWV_REG_BUILD);
	s->loading = false;
	return err;
}

union swv_arg {
	struct swv_info info;
	struct swv_ch_open open;
	struct swv_ch_queue queue;
	struct swv_ch_stop stop;
	struct swv_ch_status status;
	struct swv_time time;
	struct swv_reg reg;
	struct swv_events events;
	struct swv_load_begin begin;
	struct swv_load_data data;
	struct swv_load_status loaded;
};

static int swv_call_locked(struct swv_dev *s, unsigned int cmd, union swv_arg *a)
{
	struct swv_info *i = &a->info;
	u16 link = 0;
	u32 hi;

	switch (cmd) {
	case SWV_IOC_INFO:
		i->id_magic = rd(s, SWV_REG_ID);
		i->abi_version = rd(s, SWV_REG_ABI);
		i->build_id = rd(s, SWV_REG_BUILD);
		i->capabilities = rd(s, SWV_REG_CAPS);
		i->variant = rd(s, SWV_REG_VARIANT);
		i->boot_id_lo = rd(s, SWV_REG_BOOT_LO);
		i->boot_id_hi = rd(s, SWV_REG_BOOT_HI);
		if (!pcie_capability_read_word(s->pdev, PCI_EXP_LNKSTA, &link)) {
			i->link_speed = link & PCI_EXP_LNKSTA_CLS;
			i->link_width = (link & PCI_EXP_LNKSTA_NLW) >> PCI_EXP_LNKSTA_NLW_SHIFT;
		}
		i->channels = SWV_CHANNELS;
		i->fm_channels = SWV_FM_CHANNELS;
		i->dab_first = SWV_DAB_FIRST;
		i->slots = SWV_RING_MAX;
		i->fm_slot_bytes = SWV_FM_SLOT_BYTES;
		i->dab_slot_bytes = SWV_DAB_SLOT_BYTES;
		return 0;
	case SWV_IOC_CH_OPEN:
		return swv_ch_open_locked(s, &a->open);
	case SWV_IOC_CH_QUEUE:
		return swv_ch_queue_locked(s, &a->queue);
	case SWV_IOC_CH_STOP:
		return swv_ch_stop_locked(s, &a->stop);
	case SWV_IOC_CH_STATUS:
		return swv_ch_status_locked(s, &a->status);
	case SWV_IOC_TIME:
		a->time.now = rd(s, SWV_REG_TIME_LO);
		a->time.monotonic_ns = ktime_get_ns();
		hi = rd(s, SWV_REG_TIME_HI);
		a->time.now |= (u64)hi << 32;
		a->time.pps_time = rd(s, SWV_REG_PPS_LO);
		a->time.pps_time |= (u64)rd(s, SWV_REG_PPS_HI) << 32;
		a->time.pps_count = rd(s, SWV_REG_PPS_COUNT);
		a->time.epoch = rd(s, SWV_REG_TIME_EPOCH);
		a->time.status = rd(s, SWV_REG_TIME_STATUS);
		return 0;
	case SWV_IOC_REG_READ:
		if ((a->reg.offset & 3) || a->reg.offset >= SWV_MBOX_TX)
			return -EINVAL;
		a->reg.value = rd(s, a->reg.offset);
		return 0;
	case SWV_IOC_EVENTS:
		spin_lock_irq(&s->event_lock);
		a->events.irq = s->events;
		a->events.channels = s->event_channels;
		s->events = 0;
		s->event_channels = 0;
		spin_unlock_irq(&s->event_lock);
		return 0;
	case SWV_IOC_LOAD_BEGIN:
		return swv_load_begin_locked(s, &a->begin);
	case SWV_IOC_LOAD_END:
		return swv_load_end_locked(s, &a->loaded);
	case SWV_IOC_LOAD_ABORT:
		swv_load_abort_locked(s);
		return 0;
	default:
		return -ENOTTY;
	}
}

static long swv_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	struct swv_dev *s = file->private_data;
	void __user *user = (void __user *)arg;
	union swv_arg *a;
	u32 *words = NULL;
	u32 beat = 0;
	long err;

	if (_IOC_TYPE(cmd) != SWV_IOC_MAGIC)
		return -ENOTTY;

	/* The heartbeat waits for nothing but the device being there. */
	if (cmd == SWV_IOC_HEARTBEAT) {
		if (get_user(beat, (u32 __user *)user))
			return -EFAULT;
		err = swv_get(s);
		if (err)
			return err;
		wr(s, SWV_REG_HEARTBEAT, beat);
		swv_put(s);
		return 0;
	}

	if (_IOC_SIZE(cmd) > sizeof(*a))
		return -ENOTTY;
	a = kzalloc(sizeof(*a), GFP_KERNEL);
	if (!a)
		return -ENOMEM;
	if ((_IOC_DIR(cmd) & _IOC_WRITE) && copy_from_user(a, user, _IOC_SIZE(cmd))) {
		err = -EFAULT;
		goto out;
	}
	/* What must be copied from the caller is copied before any lock is taken. */
	if (cmd == SWV_IOC_LOAD_DATA) {
		if (!a->data.length || (a->data.length & 3) || a->data.length > SWV_LOAD_MAX_BYTES || a->data.reserved) {
			err = -EINVAL;
			goto out;
		}
		words = kvmalloc(a->data.length, GFP_KERNEL);
		if (!words) {
			err = -ENOMEM;
			goto out;
		}
		if (copy_from_user(words, u64_to_user_ptr(a->data.data), a->data.length)) {
			err = -EFAULT;
			goto out;
		}
	}
	err = swv_get(s);
	if (err)
		goto out;
	mutex_lock(&s->lock);
	err = cmd == SWV_IOC_LOAD_DATA ? swv_load_words_locked(s, words, a->data.length / 4) : swv_call_locked(s, cmd, a);
	mutex_unlock(&s->lock);
	swv_put(s);
	if (!err && (_IOC_DIR(cmd) & _IOC_READ) && copy_to_user(user, a, _IOC_SIZE(cmd)))
		err = -EFAULT;
out:
	kvfree(words);
	kfree(a);
	return err;
}

static int swv_open(struct inode *inode, struct file *file)
{
	struct swv_dev *s = container_of(file->private_data, struct swv_dev, misc);
	int err;

	if (test_and_set_bit(0, &s->opened))
		return -EBUSY;
	err = swv_get(s);
	if (err) {
		clear_bit(0, &s->opened);
		return err;
	}
	kref_get(&s->ref);
	s->mapping = file->f_mapping;
	file->private_data = s;
	swv_put(s);
	return 0;
}

/* The process ended or closed: its channels stop. The heartbeat stops with it, and the device mutes by itself. */
static int swv_release(struct inode *inode, struct file *file)
{
	struct swv_dev *s = file->private_data;

	if (!swv_get(s)) {
		mutex_lock(&s->lock);
		swv_load_abort_locked(s);
		swv_stop_all(s);
		mutex_unlock(&s->lock);
		swv_put(s);
	}
	/* Nothing is mapped any more, and the inode may go: forget it. */
	down_read(&s->alive);
	s->mapping = NULL;
	up_read(&s->alive);
	clear_bit(0, &s->opened);
	kref_put(&s->ref, swv_release_dev);
	return 0;
}

static const struct file_operations swv_fops = {
	.owner = THIS_MODULE,
	.open = swv_open,
	.release = swv_release,
	.read = swv_read,
	.write = swv_write,
	.poll = swv_poll,
	.mmap = swv_mmap,
	.unlocked_ioctl = swv_ioctl,
	.compat_ioctl = compat_ptr_ioctl,
};

static int swv_alloc_buffers(struct swv_dev *s)
{
	struct device *dev = &s->pdev->dev;
	unsigned int c;

	for (c = 0; c < SWV_CHANNELS; c++) {
		struct swv_channel *ch = &s->ch[c];

		if (!ch_exists(c))
			continue;
		ch->slot_bytes = ch_is_fm(c) ? SWV_FM_SLOT_BYTES : SWV_DAB_SLOT_BYTES;
		ch->buf_bytes = PAGE_ALIGN((size_t)ch->slot_bytes * SWV_RING_MAX);
		ch->ring = dma_alloc_coherent(dev, SWV_RING_MAX * SWV_DESC_BYTES, &ch->ring_dma, GFP_KERNEL);
		ch->buf = dma_alloc_coherent(dev, ch->buf_bytes, &ch->buf_dma, GFP_KERNEL);
		if (!ch->ring || !ch->buf)
			return -ENOMEM;
	}
	return 0;
}

static int swv_probe(struct pci_dev *pdev, const struct pci_device_id *id)
{
	struct swv_dev *s;
	u32 magic, abi;
	int err;

	s = kzalloc(sizeof(*s), GFP_KERNEL);
	if (!s)
		return -ENOMEM;
	kref_init(&s->ref);
	init_rwsem(&s->alive);
	mutex_init(&s->lock);
	spin_lock_init(&s->event_lock);
	init_waitqueue_head(&s->wait);
	INIT_DELAYED_WORK(&s->watch, swv_watch);
	s->pdev = pci_dev_get(pdev);
	pci_set_drvdata(pdev, s);

	err = pcim_enable_device(pdev);
	if (err)
		goto fail;
	err = -ENODEV;
	if (pci_resource_len(pdev, 0) < SWV_BAR0_BYTES)
		goto fail;
	err = pci_request_region(pdev, 0, SWV_NAME);
	if (err)
		goto fail;
	s->bar = pci_iomap(pdev, 0, SWV_BAR0_BYTES);
	if (!s->bar) {
		err = -ENOMEM;
		goto fail_region;
	}
	magic = rd(s, SWV_REG_ID);
	abi = rd(s, SWV_REG_ABI);
	if (magic != SWV_ID_MAGIC || abi != SWV_ABI_VERSION) {
		dev_err(&pdev->dev, "unknown identity %#x or version %#x\n", magic, abi);
		err = -ENODEV;
		goto fail_map;
	}
	err = swv_boot_id(s);
	if (err)
		goto fail_map;
	err = dma_set_mask_and_coherent(&pdev->dev, DMA_BIT_MASK(64));
	if (err)
		err = dma_set_mask_and_coherent(&pdev->dev, DMA_BIT_MASK(32));
	if (err)
		goto fail_map;
	err = swv_alloc_buffers(s);
	if (err)
		goto fail_buffers;
	swv_stop_all(s);
	wr(s, SWV_REG_LOAD_CTRL, SWV_LOAD_CTRL_ABORT);
	pci_set_master(pdev);

	err = pci_alloc_irq_vectors(pdev, 1, 1, PCI_IRQ_MSI | PCI_IRQ_MSIX);
	if (err < 0)
		goto fail_master;
	s->irq = pci_irq_vector(pdev, 0);
	err = request_threaded_irq(s->irq, NULL, swv_irq, IRQF_ONESHOT, SWV_NAME, s);
	if (err)
		goto fail_vectors;
	wr(s, SWV_REG_IRQ_STATUS, SWV_IRQ_ALL);
	wr(s, SWV_REG_IRQ_MASK, SWV_IRQ_ALL);

	s->misc.minor = MISC_DYNAMIC_MINOR;
	s->misc.name = "synwave0";
	s->misc.fops = &swv_fops;
	s->misc.parent = &pdev->dev;
	s->misc.mode = 0660;
	err = misc_register(&s->misc);
	if (err)
		goto fail_irq;
	schedule_delayed_work(&s->watch, msecs_to_jiffies(SWV_POLL_MS));
	return 0;

fail_irq:
	wr(s, SWV_REG_IRQ_MASK, 0);
	free_irq(s->irq, s);
fail_vectors:
	pci_free_irq_vectors(pdev);
fail_master:
	pci_clear_master(pdev);
fail_buffers:
	swv_free_buffers(s);
fail_map:
	pci_iounmap(pdev, s->bar);
fail_region:
	pci_release_region(pdev, 0);
fail:
	kref_put(&s->ref, swv_release_dev);
	return err;
}

static void swv_remove(struct pci_dev *pdev)
{
	struct swv_dev *s = pci_get_drvdata(pdev);

	misc_deregister(&s->misc);
	WRITE_ONCE(s->dead, true);
	wake_up_all(&s->wait);
	cancel_delayed_work_sync(&s->watch);

	down_write(&s->alive);
	wr(s, SWV_REG_IRQ_MASK, 0);
	swv_load_abort_locked(s);
	swv_stop_all(s);
	free_irq(s->irq, s);
	pci_free_irq_vectors(pdev);
	pci_clear_master(pdev);
	/* A process may still have the buffers mapped: take the pages from it (it gets SIGBUS) before freeing them. */
	if (s->mapping)
		unmap_mapping_range(s->mapping, 0, 0, 1);
	swv_free_buffers(s);
	pci_iounmap(pdev, s->bar);
	pci_release_region(pdev, 0);
	up_write(&s->alive);
	kref_put(&s->ref, swv_release_dev);
}

static const struct pci_device_id swv_ids[] = {
	{ PCI_DEVICE(SWV_PCI_VENDOR, SWV_PCI_DEVICE) },
	{ }
};
MODULE_DEVICE_TABLE(pci, swv_ids);

static struct pci_driver swv_driver = {
	.name = SWV_NAME,
	.id_table = swv_ids,
	.probe = swv_probe,
	.remove = swv_remove,
};
module_pci_driver(swv_driver);

MODULE_DESCRIPTION("SYNWAVE signal FPGA over PCIe");
MODULE_AUTHOR("JuanenRac (Electro Hobby 3D)");
MODULE_LICENSE("GPL");
