// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * SYNWAVE - tests/fpga_emulator/synwave_model.c
 * Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
 *
 * SIMULATED signal FPGA. See synwave_model.h.
 */
#ifdef SWM_IN_QEMU
#include "qemu/osdep.h"
#endif
#include <string.h>

#include "synwave_model.h"

#define SWM_BUILD_ID	0x51000001U

uint32_t swm_crc32c(uint32_t crc, const void *data, size_t len)
{
	const uint8_t *p = data;
	int bit;

	crc = ~crc;
	while (len--) {
		crc ^= *p++;
		for (bit = 0; bit < 8; bit++)
			crc = (crc >> 1) ^ (0x82f63b78U & (0U - (crc & 1U)));
	}
	return ~crc;
}

static uint32_t le32(const uint8_t *p)
{
	return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static void update_irq(struct swm *m)
{
	if ((m->irq_status & m->irq_mask) && !(m->faults & SWM_FAULT_NO_IRQ))
		m->host.raise_irq(m->host.opaque);
}

static void post(struct swm *m, uint32_t bits)
{
	m->irq_status |= bits;
	update_irq(m);
}

static void post_channel(struct swm *m, unsigned int c, uint32_t bits)
{
	m->irq_channels |= 1U << c;
	post(m, bits);
}

static bool ch_exists(unsigned int c)
{
	return c < SWV_FM_CHANNELS || (c >= SWV_DAB_FIRST && c < SWV_CHANNELS);
}

static void flush_channel(struct swm_channel *ch)
{
	ch->producer = ch->consumer = 0;
	ch->head = ch->level = 0;
	ch->ctrl = 0;
	ch->ended = false;
	ch->state = SWV_CH_OFF;
	ch->cause = SWV_CAUSE_NONE;
}

static void reconfigure(struct swm *m)
{
	unsigned int c;

	m->boot_lo = m->boot_hi = 0;
	m->boot_fixed = false;
	m->irq_status = m->irq_mask = m->irq_channels = 0;
	m->heartbeat = 0;
	for (c = 0; c < SWV_CHANNELS; c++) {
		memset(&m->ch[c], 0, sizeof(m->ch[c]));
	}
	memset(&m->tx, 0, sizeof(m->tx));
	memset(&m->rx, 0, sizeof(m->rx));
	m->epoch++;
}

void swm_init(struct swm *m, const struct swm_host *host)
{
	memset(m, 0, sizeof(*m));
	m->host = *host;
	m->build_id = SWM_BUILD_ID;
}

static void channel_fault(struct swm *m, unsigned int c, uint32_t cause)
{
	struct swm_channel *ch = &m->ch[c];

	ch->state = SWV_CH_FAULT;
	ch->cause = cause;
	ch->cnt_error++;
	ch->level = ch->head = 0;
	post_channel(m, c, SWV_IRQ_CH_FAULT);
}

/* Everything is checked before any data is read: a bad descriptor causes no access to the address it names. */
static uint32_t check_descriptor(const struct swm *m, unsigned int c, uint64_t addr, uint32_t length, uint32_t word,
				 uint64_t emit)
{
	bool fm = c < SWV_FM_CHANNELS;

	if (addr & (SWV_DMA_ALIGN - 1))
		return SWV_CAUSE_ALIGN;
	if (fm ? length != SWV_FM_BLOCK_BYTES : (length < SWV_DAB_MIN_BYTES || length > SWV_DAB_MAX_BYTES))
		return SWV_CAUSE_LENGTH;
	if ((addr & (SWV_DMA_BOUNDARY - 1)) + length > SWV_DMA_BOUNDARY)
		return SWV_CAUSE_ALIGN;
	if ((word & 0xff) != c)
		return SWV_CAUSE_CHANNEL;
	if (((word >> 8) & 0xff) != (fm ? SWV_FORMAT_FM : SWV_FORMAT_DAB))
		return SWV_CAUSE_FORMAT;
	if ((word >> 16) & ~SWV_FLAG_ALL)
		return SWV_CAUSE_RESERVED;
	if (emit > m->now + SWV_MAX_LEAD_UNITS)
		return SWV_CAUSE_TIME;
	return SWV_CAUSE_NONE;
}

/* Takes what was handed over into the store of the channel; CONSUMER moves when the data is in. */
static void fetch(struct swm *m, unsigned int c)
{
	struct swm_channel *ch = &m->ch[c];
	uint8_t d[SWV_DESC_BYTES], data[SWV_DMA_BOUNDARY];
	bool took = false;

	while ((ch->ctrl & SWV_CTRL_ENABLE) && ch->state != SWV_CH_FAULT && !(m->faults & SWM_FAULT_STOPPED) &&
	       ch->level < SWV_STORE_BLOCKS && ch->consumer != ch->producer) {
		uint64_t ring = (uint64_t)ch->ring_hi << 32 | ch->ring_lo;
		uint64_t addr, emit;
		uint32_t length, word, cause;
		struct swm_block *b;

		if (!m->host.dma_read(m->host.opaque, ring + (uint64_t)(ch->consumer & (ch->ring_size - 1)) * SWV_DESC_BYTES,
				      d, sizeof(d))) {
			channel_fault(m, c, SWV_CAUSE_READ);
			return;
		}
		addr = le32(d) | (uint64_t)le32(d + 4) << 32;
		length = le32(d + 8);
		word = le32(d + 12);
		emit = le32(d + 24) | (uint64_t)le32(d + 28) << 32;
		cause = check_descriptor(m, c, addr, length, word, emit);
		if (cause) {
			channel_fault(m, c, cause);
			return;
		}
		if (le32(d + 20) != ch->generation) {
			ch->cnt_generation++;
			ch->consumer++;
			took = true;
			continue;
		}
		if ((m->faults & SWM_FAULT_DMA_READ) || !m->host.dma_read(m->host.opaque, addr, data, length)) {
			channel_fault(m, c, SWV_CAUSE_READ);
			return;
		}
		m->data_crc = swm_crc32c(m->data_crc, data, length);
		m->dma_bytes += length;
		b = &ch->store[(ch->head + ch->level) % SWV_STORE_BLOCKS];
		b->emit_time = emit;
		b->units = c < SWV_FM_CHANNELS ? SWV_FM_BLOCK_UNITS : SWV_DAB_FRAME_UNITS;
		b->sequence = le32(d + 16);
		b->flags = word >> 16;
		ch->level++;
		ch->consumer++;
		took = true;
		if (ch->state == SWV_CH_EMPTY)
			ch->state = SWV_CH_FILL;
	}
	if (took) {
		post_channel(m, c, SWV_IRQ_CONSUMED);
	}
}

static void pop(struct swm_channel *ch)
{
	ch->head = (ch->head + 1) % SWV_STORE_BLOCKS;
	ch->level--;
}

static void run_channel(struct swm *m, unsigned int c)
{
	struct swm_channel *ch = &m->ch[c];
	unsigned int i;

	if (!(ch->ctrl & SWV_CTRL_ENABLE) || ch->state == SWV_CH_FAULT)
		return;
	fetch(m, c);
	if (ch->state == SWV_CH_FILL) {
		bool enough = ch->level >= SWV_START_LEVEL;

		for (i = 0; i < ch->level; i++)
			enough |= !!(ch->store[(ch->head + i) % SWV_STORE_BLOCKS].flags & SWV_FLAG_END);
		if (enough)
			ch->state = SWV_CH_READY;
	}
	while ((ch->state == SWV_CH_READY || ch->state == SWV_CH_RUN) && ch->level) {
		struct swm_block *b = &ch->store[ch->head];

		if (b->emit_time + b->units <= m->now) {
			ch->cnt_late++;
			pop(ch);
		} else if (b->emit_time <= m->now) {
			ch->state = SWV_CH_RUN;
			ch->last_sequence = b->sequence;
			ch->cnt_played++;
			ch->ended = !!(b->flags & SWV_FLAG_END);
			m->blocks++;
			pop(ch);
			if (ch->level == ch->low_level && !ch->ended)
				post_channel(m, c, SWV_IRQ_LOW_LEVEL);
		} else {
			break;
		}
		fetch(m, c);
		if (ch->state == SWV_CH_FAULT)
			return;
	}
	if (ch->ended && !ch->level) {
		ch->state = SWV_CH_OFF;
		ch->ctrl = 0;
		ch->ended = false;
	} else if ((ch->state == SWV_CH_RUN || ch->state == SWV_CH_READY) && !ch->level) {
		if (ch->ctrl & SWV_CTRL_DRAIN) {
			ch->state = SWV_CH_OFF;
			ch->ctrl = 0;
		} else {
			ch->state = SWV_CH_EMPTY;
			ch->cnt_empty++;
		}
	}
}

static void take_frame(struct swm *m)
{
	if (!m->tx.doorbell || m->rx.doorbell || (m->faults & SWM_FAULT_MBOX_STUCK))
		return;
	memcpy(m->rx.data, m->tx.data, m->tx.length);
	m->rx.length = m->tx.length;
	m->rx.doorbell = 1;
	m->rx.count++;
	m->tx.doorbell = 0;
	m->frames++;
	post(m, SWV_IRQ_MBOX_RX | SWV_IRQ_MBOX_TXFREE);
}

void swm_tick(struct swm *m, uint64_t now)
{
	unsigned int c;

	if (now > m->now)
		m->now = now;
	for (c = 0; c < SWV_CHANNELS; c++)
		if (ch_exists(c))
			run_channel(m, c);
	take_frame(m);
	if (m->load_state == SWV_LOAD_CHECKING) {
		if ((m->faults & SWM_FAULT_LOAD) || m->load_running_crc != m->load_crc) {
			m->load_state = SWV_LOAD_ERROR;
			m->load_cause = (m->faults & SWM_FAULT_LOAD) ? 2 : 1;
		} else {
			reconfigure(m);
			m->build_id = m->load_first_word;
			m->load_state = SWV_LOAD_DONE;
			m->loads++;
		}
		post(m, SWV_IRQ_LOAD);
	}
}

static uint32_t box_read(const struct swm_box *box, uint32_t offset)
{
	if (offset == SWV_MBOX_LENGTH)
		return box->length;
	if (offset == SWV_MBOX_DOORBELL)
		return box->doorbell;
	if (offset == SWV_MBOX_COUNT)
		return box->count;
	if (offset + 4 <= SWV_FRAME_MAX)
		return le32(box->data + offset);
	return 0;
}

static uint32_t channel_read(const struct swm_channel *ch, uint32_t reg)
{
	switch (reg) {
	case SWV_CH_RING_LO: return ch->ring_lo;
	case SWV_CH_RING_HI: return ch->ring_hi;
	case SWV_CH_RING_SIZE: return ch->ring_size;
	case SWV_CH_CTRL: return ch->ctrl;
	case SWV_CH_PRODUCER: return ch->producer;
	case SWV_CH_CONSUMER: return ch->consumer;
	case SWV_CH_GENERATION: return ch->generation;
	case SWV_CH_STATE: return ch->state | ch->cause << 8;
	case SWV_CH_LEVEL: return ch->level;
	case SWV_CH_LOW_LEVEL: return ch->low_level;
	case SWV_CH_CNT_EMPTY: return ch->cnt_empty;
	case SWV_CH_CNT_LATE: return ch->cnt_late;
	case SWV_CH_CNT_GENERATION: return ch->cnt_generation;
	case SWV_CH_CNT_ERROR: return ch->cnt_error;
	case SWV_CH_LAST_SEQUENCE: return ch->last_sequence;
	case SWV_CH_CNT_PLAYED: return ch->cnt_played;
	default: return 0;
	}
}

uint32_t swm_read(struct swm *m, uint32_t offset)
{
	if (m->faults & SWM_FAULT_LINK_DOWN)
		return ~0U;
	if (offset >= SWV_CH_BASE && offset < SWV_CH_BASE + SWV_CH_STRIDE * SWV_CHANNELS) {
		unsigned int c = (offset - SWV_CH_BASE) / SWV_CH_STRIDE;

		return ch_exists(c) ? channel_read(&m->ch[c], (offset - SWV_CH_BASE) % SWV_CH_STRIDE) : 0;
	}
	if (offset >= SWV_MBOX_TX && offset < SWV_MBOX_TX + SWV_MBOX_BYTES)
		return box_read(&m->tx, offset - SWV_MBOX_TX);
	if (offset >= SWV_MBOX_RX && offset < SWV_MBOX_RX + SWV_MBOX_BYTES)
		return box_read(&m->rx, offset - SWV_MBOX_RX);
	switch (offset) {
	case SWV_REG_ID: return SWV_ID_MAGIC;
	case SWV_REG_ABI: return SWV_ABI_VERSION;
	case SWV_REG_BUILD: return m->build_id;
	case SWV_REG_CAPS: return SWV_CHANNELS;
	case SWV_REG_VARIANT: return 1;
	case SWV_REG_BOOT_LO: return m->boot_lo;
	case SWV_REG_BOOT_HI: return m->boot_hi;
	case SWV_REG_STATUS: return (m->faults & SWM_FAULT_ARMED) ? SWV_STATUS_ARMED : SWV_STATUS_MUTED;
	case SWV_REG_HEARTBEAT: return m->heartbeat;
	case SWV_REG_IRQ_STATUS: return m->irq_status;
	case SWV_REG_IRQ_MASK: return m->irq_mask;
	case SWV_REG_IRQ_CHANNELS: return m->irq_channels;
	case SWV_REG_TIME_LO:
		m->time_hi_held = m->now >> 32;
		return (uint32_t)m->now;
	case SWV_REG_TIME_HI: return m->time_hi_held;
	case SWV_REG_PPS_LO:
		m->pps_hi_held = m->pps_time >> 32;
		return (uint32_t)m->pps_time;
	case SWV_REG_PPS_HI: return m->pps_hi_held;
	case SWV_REG_PPS_COUNT: return m->pps_count;
	case SWV_REG_TIME_STATUS: return 1U | (m->pps_count ? 2U : 0U) | 4U;	/* bit 2: not from a converter clock */
	case SWV_REG_TIME_EPOCH: return m->epoch;
	case SWV_REG_LOAD_STATUS: return m->load_state | m->load_cause << 8;
	case SWV_REG_LOAD_LENGTH: return m->load_length;
	case SWV_REG_LOAD_CRC: return m->load_crc;
	case SWV_REG_LOAD_COUNT: return m->load_count;
	case SWV_REG_LOAD_FREE: return m->load_state == SWV_LOAD_RECEIVING ? 1024 : 0;
	default: return 0;
	}
}

static void box_write(struct swm_box *box, uint32_t offset, uint32_t value)
{
	unsigned int i;

	if (box->doorbell)
		return;		/* a full box is not overwritten */
	if (offset == SWV_MBOX_LENGTH) {
		box->length = value;
	} else if (offset + 4 <= SWV_FRAME_MAX) {
		for (i = 0; i < 4; i++)
			box->data[offset + i] = value >> (8 * i);
	}
}

static void channel_write(struct swm *m, unsigned int c, uint32_t reg, uint32_t value)
{
	struct swm_channel *ch = &m->ch[c];
	bool running = ch->state != SWV_CH_OFF;

	switch (reg) {
	case SWV_CH_RING_LO:
		if (!running)
			ch->ring_lo = value;
		break;
	case SWV_CH_RING_HI:
		if (!running)
			ch->ring_hi = value;
		break;
	case SWV_CH_RING_SIZE:
		if (!running)
			ch->ring_size = value;
		break;
	case SWV_CH_LOW_LEVEL:
		ch->low_level = value;
		break;
	case SWV_CH_GENERATION:
		break;		/* read only */
	case SWV_CH_CTRL:
		if (value & SWV_CTRL_FLUSH) {
			flush_channel(ch);
			break;
		}
		ch->ctrl = value & (SWV_CTRL_ENABLE | SWV_CTRL_DRAIN);
		if ((ch->ctrl & SWV_CTRL_ENABLE) && ch->state == SWV_CH_OFF) {
			if (ch->ring_size < SWV_RING_MIN || ch->ring_size > SWV_RING_MAX ||
			    (ch->ring_size & (ch->ring_size - 1)) || (ch->ring_lo & 4095))
				channel_fault(m, c, SWV_CAUSE_ALIGN);
			else
				ch->state = SWV_CH_FILL;
		}
		break;
	case SWV_CH_PRODUCER:
		if (ch->state == SWV_CH_FAULT)
			break;
		if (value - ch->consumer > ch->ring_size)
			channel_fault(m, c, SWV_CAUSE_OVERRUN);
		else
			ch->producer = value;
		break;
	default:
		break;
	}
}

void swm_write(struct swm *m, uint32_t offset, uint32_t value)
{
	uint8_t word[4] = { value, value >> 8, value >> 16, value >> 24 };

	if (m->faults & SWM_FAULT_LINK_DOWN)
		return;
	if (offset >= SWV_CH_BASE && offset < SWV_CH_BASE + SWV_CH_STRIDE * SWV_CHANNELS) {
		unsigned int c = (offset - SWV_CH_BASE) / SWV_CH_STRIDE;

		if (ch_exists(c))
			channel_write(m, c, (offset - SWV_CH_BASE) % SWV_CH_STRIDE, value);
		return;
	}
	if (offset >= SWV_MBOX_TX && offset < SWV_MBOX_TX + SWV_MBOX_BYTES) {
		if (offset - SWV_MBOX_TX != SWV_MBOX_DOORBELL) {
			box_write(&m->tx, offset - SWV_MBOX_TX, value);
		} else if ((value & 1) && !m->tx.doorbell && m->tx.length >= SWV_FRAME_MIN &&
			   m->tx.length <= SWV_FRAME_MAX) {
			m->tx.doorbell = 1;
			m->tx.count++;
		}
		return;
	}
	if (offset >= SWV_MBOX_RX && offset < SWV_MBOX_RX + SWV_MBOX_BYTES) {
		if (offset - SWV_MBOX_RX == SWV_MBOX_DOORBELL && !(value & 1))
			m->rx.doorbell = 0;
		return;
	}
	switch (offset) {
	case SWV_REG_BOOT_LO:
		if (!m->boot_fixed)
			m->boot_lo = value;
		break;
	case SWV_REG_BOOT_HI:
		if (!m->boot_fixed) {
			m->boot_hi = value;
			m->boot_fixed = true;
		}
		break;
	case SWV_REG_HEARTBEAT:
		m->heartbeat = value;
		m->beats++;
		break;
	case SWV_REG_IRQ_STATUS:
		m->irq_status &= ~value;
		update_irq(m);
		break;
	case SWV_REG_IRQ_MASK:
		m->irq_mask = value;
		update_irq(m);
		break;
	case SWV_REG_IRQ_CHANNELS:
		m->irq_channels &= ~value;
		break;
	case SWV_REG_LOAD_CTRL:
		if (value & SWV_LOAD_CTRL_ABORT) {
			m->load_state = SWV_LOAD_IDLE;
			m->load_cause = 0;
		} else if ((value & SWV_LOAD_CTRL_START) && m->load_state != SWV_LOAD_RECEIVING &&
			   m->load_length && m->load_length <= SWV_LOAD_MAX_BYTES && !(m->load_length & 3)) {
			m->load_state = SWV_LOAD_RECEIVING;
			m->load_cause = 0;
			m->load_count = m->load_running_crc = m->load_first_word = 0;
		}
		break;
	case SWV_REG_LOAD_LENGTH:
		m->load_length = value;
		break;
	case SWV_REG_LOAD_CRC:
		m->load_crc = value;
		break;
	case SWV_REG_LOAD_DATA:
		if (m->load_state != SWV_LOAD_RECEIVING)
			break;
		if (!m->load_count)
			m->load_first_word = value;
		m->load_running_crc = swm_crc32c(m->load_running_crc, word, 4);
		m->load_count += 4;
		if (m->load_count >= m->load_length)
			m->load_state = SWV_LOAD_CHECKING;
		break;
	default:
		break;		/* everything else is read only */
	}
}

uint32_t swm_ctl_read(struct swm *m, uint32_t offset)
{
	switch (offset) {
	case SWM_CTL_FAULTS: return m->faults;
	case SWM_CTL_BEATS: return m->beats;
	case SWM_CTL_BEAT: return m->heartbeat;
	case SWM_CTL_FRAMES: return m->frames;
	case SWM_CTL_BLOCKS: return m->blocks;
	case SWM_CTL_DATA_CRC: return m->data_crc;
	case SWM_CTL_DMA_BYTES: return m->dma_bytes;
	case SWM_CTL_LOADS: return m->loads;
	default: return 0;
	}
}

void swm_ctl_write(struct swm *m, uint32_t offset, uint32_t value)
{
	if (offset == SWM_CTL_FAULTS) {
		m->faults = value;
		update_irq(m);
	} else if (offset == SWM_CTL_DATA_CRC) {
		m->data_crc = value;
	} else if (offset == SWM_CTL_COMMAND && value == SWM_CMD_RECONFIGURE) {
		reconfigure(m);
	} else if (offset == SWM_CTL_COMMAND && value == SWM_CMD_PPS) {
		m->pps_time = m->now;
		m->pps_count++;
	}
}
