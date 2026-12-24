/* SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-or-later */
/*
 * SYNWAVE - tools/kernel/synwave_fpga_map.h
 * Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
 *
 * The map the driver and the emulated device are built with, and the values that are part of the interface and not of
 * one unit.
 */
#ifndef SYNWAVE_FPGA_MAP_H
#define SYNWAVE_FPGA_MAP_H

#ifdef SWV_MAP_FILE
#include SWV_MAP_FILE
#else
#include "synwave_fpga_map_example.h"
#endif

/* States of a channel (SWV_CH_STATE bits 7:0). */
#define SWV_CH_OFF		0
#define SWV_CH_FILL		1
#define SWV_CH_READY		2
#define SWV_CH_RUN		3
#define SWV_CH_EMPTY		4
#define SWV_CH_FAULT		5

/* Last cause of a channel (bits 15:8). */
#define SWV_CAUSE_NONE		0
#define SWV_CAUSE_ALIGN		1
#define SWV_CAUSE_LENGTH	2
#define SWV_CAUSE_CHANNEL	3
#define SWV_CAUSE_FORMAT	4
#define SWV_CAUSE_RESERVED	5
#define SWV_CAUSE_TIME		6
#define SWV_CAUSE_OVERRUN	7
#define SWV_CAUSE_READ		8

/* SWV_CH_CTRL. */
#define SWV_CTRL_ENABLE		(1U << 0)
#define SWV_CTRL_DRAIN		(1U << 1)
#define SWV_CTRL_FLUSH		(1U << 2)	/* clears itself; PRODUCER and CONSUMER go back to 0 */

/* Descriptor of 32 bytes, little-endian. */
#define SWV_DESC_BYTES		32
#define SWV_DMA_ALIGN		64
#define SWV_DMA_BOUNDARY	8192
#define SWV_FORMAT_FM		1
#define SWV_FORMAT_DAB		2
#define SWV_FLAG_START		(1U << 0)
#define SWV_FLAG_END		(1U << 1)
#define SWV_FLAG_SUBSTITUTE	(1U << 2)
#define SWV_FLAG_ALL		7U

/* Image loading. */
#define SWV_LOAD_CTRL_START	(1U << 0)
#define SWV_LOAD_CTRL_ABORT	(1U << 1)
#define SWV_LOAD_IDLE		0
#define SWV_LOAD_RECEIVING	1
#define SWV_LOAD_CHECKING	2
#define SWV_LOAD_DONE		3
#define SWV_LOAD_ERROR		4

#endif
