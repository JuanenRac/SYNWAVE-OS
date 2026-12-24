/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * SYNWAVE - tests/fpga_emulator/synwave_model.h
 * Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
 *
 * SIMULATED signal FPGA, in plain C: the registers, the DMA rings, the channels, the mailboxes and the image loader as
 * the driver sees them. It is a stand-in to test software: it proves no timing and no hardware. There is no RF path in
 * it and its status always reads disarmed and muted. The mailboxes send back what they receive: it speaks no protocol.
 */
#ifndef SYNWAVE_MODEL_H
#define SYNWAVE_MODEL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "synwave_fpga_map.h"

/* The test window (BAR1 of the emulated device): faults on demand and what was seen. The driver never maps it. */
#define SWM_CTL_FAULTS		0x00	/* SWM_FAULT_* */
#define SWM_CTL_COMMAND		0x04	/* SWM_CMD_* */
#define SWM_CTL_BEATS		0x08	/* heartbeat writes seen */
#define SWM_CTL_BEAT		0x0c	/* last value */
#define SWM_CTL_FRAMES		0x10	/* frames taken from the host */
#define SWM_CTL_BLOCKS		0x14	/* blocks emitted, all channels */
#define SWM_CTL_DATA_CRC	0x18	/* CRC-32C of the data of the blocks taken, in the order taken */
#define SWM_CTL_DMA_BYTES	0x1c
#define SWM_CTL_LOADS		0x20	/* images accepted */
#define SWM_CTL_BYTES		0x1000

#define SWM_FAULT_LINK_DOWN	(1U << 0)	/* every register reads all ones */
#define SWM_FAULT_NO_IRQ	(1U << 1)	/* interrupts are lost */
#define SWM_FAULT_MBOX_STUCK	(1U << 2)	/* the frame of the host is not taken */
#define SWM_FAULT_DMA_READ	(1U << 3)	/* reads of the data of a block fail */
#define SWM_FAULT_STOPPED	(1U << 4)	/* channels take nothing */
#define SWM_FAULT_LOAD		(1U << 5)	/* the image is refused */
#define SWM_FAULT_ARMED		(1U << 6)	/* the status reads armed, to see that loading is refused */

#define SWM_CMD_RECONFIGURE	1	/* a fresh configuration: identity of the boot gone, channels off */
#define SWM_CMD_PPS		2	/* one pulse of the 1PPS */

struct swm_host {
	void *opaque;
	bool (*dma_read)(void *opaque, uint64_t addr, void *to, size_t len);
	void (*raise_irq)(void *opaque);
};

struct swm_block {
	uint64_t emit_time;
	uint32_t units;
	uint32_t sequence;
	uint16_t flags;
};

struct swm_channel {
	uint32_t ring_lo, ring_hi, ring_size, ctrl, producer, consumer, generation, low_level;
	uint32_t state, cause, cnt_empty, cnt_late, cnt_generation, cnt_error, last_sequence, cnt_played;
	struct swm_block store[SWV_STORE_BLOCKS];
	uint32_t head, level;
	bool ended;
};

struct swm_box {
	uint8_t data[SWV_FRAME_MAX];
	uint32_t length, doorbell, count;
};

struct swm {
	struct swm_host host;
	uint64_t now;		/* units of SWV_TIME_HZ */
	uint32_t build_id, boot_lo, boot_hi;
	bool boot_fixed;
	uint32_t irq_status, irq_mask, irq_channels;
	uint32_t heartbeat, beats;
	uint32_t time_hi_held, pps_hi_held, pps_count, epoch;
	uint64_t pps_time;
	struct swm_channel ch[SWV_CHANNELS];
	struct swm_box tx, rx;
	uint32_t load_state, load_cause, load_length, load_crc, load_count, load_running_crc, load_first_word;
	uint32_t faults, frames, blocks, data_crc, dma_bytes, loads;
};

void swm_init(struct swm *m, const struct swm_host *host);
uint32_t swm_read(struct swm *m, uint32_t offset);
void swm_write(struct swm *m, uint32_t offset, uint32_t value);
uint32_t swm_ctl_read(struct swm *m, uint32_t offset);
void swm_ctl_write(struct swm *m, uint32_t offset, uint32_t value);
void swm_tick(struct swm *m, uint64_t now);
uint32_t swm_crc32c(uint32_t crc, const void *data, size_t len);

#endif
