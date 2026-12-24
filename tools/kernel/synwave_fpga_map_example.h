/* SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-or-later */
/*
 * SYNWAVE - tools/kernel/synwave_fpga_map_example.h
 * Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
 *
 * INVENTED EXAMPLE VALUES, those of no unit. The map of a unit (identity, offsets, bit positions, sizes and times) is
 * not in this repository: a private copy of this file is given at build time (make SWV_MAP=/path/to/map.h). Built with
 * these values the driver only binds to the emulated device of tests/fpga_emulator.
 */
#ifndef SYNWAVE_FPGA_MAP_EXAMPLE_H
#define SYNWAVE_FPGA_MAP_EXAMPLE_H

/* PCI identity of the emulated device (the vendor number QEMU uses for its test devices). */
#define SWV_PCI_VENDOR		0x1234
#define SWV_PCI_DEVICE		0x5357
#define SWV_BAR0_BYTES		0x10000

/* Identity of the register bank. */
#define SWV_REG_ID		0x0900
#define SWV_REG_ABI		0x0904
#define SWV_REG_BUILD		0x0908
#define SWV_REG_CAPS		0x090c
#define SWV_REG_VARIANT		0x0910
#define SWV_REG_BOOT_LO		0x0918
#define SWV_REG_BOOT_HI		0x091c	/* writing it fixes both words until the next configuration */
#define SWV_ID_MAGIC		0x4558414dU
#define SWV_ABI_VERSION		0x000000eeU

/* State (read only) and host heartbeat. */
#define SWV_REG_STATUS		0x0a20
#define SWV_STATUS_ARMED	(1U << 25)
#define SWV_STATUS_MUTED	(1U << 26)
#define SWV_REG_HEARTBEAT	0x0b40

/* Interrupts. */
#define SWV_REG_IRQ_STATUS	0x0c00	/* write 1 to clear */
#define SWV_REG_IRQ_MASK	0x0c04	/* 1 lets through */
#define SWV_REG_IRQ_CHANNELS	0x0c08	/* one bit per channel, write 1 to clear */
#define SWV_IRQ_FAULT		(1U << 1)
#define SWV_IRQ_MBOX_RX		(1U << 3)
#define SWV_IRQ_MBOX_TXFREE	(1U << 4)
#define SWV_IRQ_LOW_LEVEL	(1U << 6)
#define SWV_IRQ_CONSUMED	(1U << 7)
#define SWV_IRQ_CH_FAULT	(1U << 9)
#define SWV_IRQ_LOAD		(1U << 11)
#define SWV_IRQ_ALL		0x00000adaU

/* Time of the device. */
#define SWV_REG_TIME_LO		0x0c10	/* reading LO holds HI */
#define SWV_REG_TIME_HI		0x0c14
#define SWV_REG_PPS_LO		0x0c18
#define SWV_REG_PPS_HI		0x0c1c
#define SWV_REG_PPS_COUNT	0x0c20
#define SWV_REG_TIME_STATUS	0x0c24
#define SWV_REG_TIME_EPOCH	0x0c28
#define SWV_TIME_HZ		1000000ULL

/* Channels: FM from 0, DAB from SWV_DAB_FIRST; the numbers in between do not exist. */
#define SWV_CHANNELS		6
#define SWV_FM_CHANNELS		3
#define SWV_DAB_FIRST		4

#define SWV_CH_BASE		0x1000
#define SWV_CH_STRIDE		0x80
#define SWV_CH_RING_LO		0x00
#define SWV_CH_RING_HI		0x04
#define SWV_CH_RING_SIZE	0x08
#define SWV_CH_CTRL		0x0c
#define SWV_CH_PRODUCER		0x10
#define SWV_CH_CONSUMER		0x14
#define SWV_CH_GENERATION	0x18
#define SWV_CH_STATE		0x1c	/* bits 7:0 state, 15:8 last cause */
#define SWV_CH_LEVEL		0x20
#define SWV_CH_LOW_LEVEL	0x24
#define SWV_CH_CNT_EMPTY	0x28
#define SWV_CH_CNT_LATE		0x2c
#define SWV_CH_CNT_GENERATION	0x30
#define SWV_CH_CNT_ERROR	0x34
#define SWV_CH_LAST_SEQUENCE	0x38
#define SWV_CH_CNT_PLAYED	0x3c

/* Rings, blocks and times. */
#define SWV_RING_MIN		4
#define SWV_RING_MAX		32
#define SWV_FM_BLOCK_BYTES	1024U
#define SWV_DAB_MIN_BYTES	64U
#define SWV_DAB_MAX_BYTES	3000U
#define SWV_FM_SLOT_BYTES	4096U
#define SWV_DAB_SLOT_BYTES	4096U
#define SWV_FM_BLOCK_UNITS	10000ULL
#define SWV_DAB_FRAME_UNITS	20000ULL
#define SWV_START_LEVEL		3	/* blocks held before the first one is emitted */
#define SWV_STORE_BLOCKS	6	/* blocks the device holds per channel */
#define SWV_MAX_LEAD_UNITS	5000000ULL

/* Frame mailboxes: the host writes TX and reads RX. */
#define SWV_MBOX_TX		0x4000
#define SWV_MBOX_RX		0x6000
#define SWV_MBOX_BYTES		0x2000
#define SWV_MBOX_LENGTH		0x1f00
#define SWV_MBOX_DOORBELL	0x1f04
#define SWV_MBOX_COUNT		0x1f08
#define SWV_FRAME_MIN		16U
#define SWV_FRAME_MAX		2048U

/* Loading of the working image through the endpoint. */
#define SWV_REG_LOAD_CTRL	0x0e00
#define SWV_REG_LOAD_STATUS	0x0e04	/* bits 7:0 state, 15:8 cause */
#define SWV_REG_LOAD_LENGTH	0x0e08
#define SWV_REG_LOAD_CRC	0x0e0c	/* CRC-32C expected */
#define SWV_REG_LOAD_COUNT	0x0e10
#define SWV_REG_LOAD_FREE	0x0e14
#define SWV_REG_LOAD_DATA	0x0e18
#define SWV_LOAD_MAX_BYTES	0x1000000U

#endif
