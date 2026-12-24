/* SPDX-License-Identifier: GPL-2.0-only WITH Linux-syscall-note OR GPL-3.0-or-later */
/*
 * SYNWAVE - tools/kernel/synwave_fpga_uapi.h
 * Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
 *
 * Calls of /dev/synwave0, opened by one process at a time.
 *
 *   write()  one whole control frame to the device; EAGAIN while the mailbox is full, ETIMEDOUT after 100 ms blocking
 *   read()   one whole control frame from the device; EMSGSIZE when it does not fit
 *   poll()   POLLIN a frame is waiting, POLLOUT the mailbox is free, POLLPRI there are events
 *   mmap()   the block buffers of channel c at offset c * SWV_MMAP_STRIDE
 *
 * The driver moves bytes and indexes. It does not read the frames, does not beat the heartbeat by itself and has no call
 * that arms, unmutes or writes a register freely.
 */
#ifndef SYNWAVE_FPGA_UAPI_H
#define SYNWAVE_FPGA_UAPI_H

#include <linux/ioctl.h>
#include <linux/types.h>

#define SWV_MMAP_STRIDE		0x100000
#define SWV_QUEUE_MAX		16

struct swv_info {
	__u32 id_magic;
	__u32 abi_version;
	__u32 build_id;
	__u32 capabilities;
	__u32 variant;
	__u32 boot_id_lo;
	__u32 boot_id_hi;
	__u32 link_speed;	/* PCIe generation, 0 when unknown */
	__u32 link_width;	/* lanes, 0 when unknown */
	__u32 channels;
	__u32 fm_channels;
	__u32 dab_first;
	__u32 slots;		/* buffers per channel */
	__u32 fm_slot_bytes;
	__u32 dab_slot_bytes;
	__u32 reserved;
};

struct swv_ch_open {
	__u32 channel;
	__u32 ring_size;	/* descriptors, a power of two */
	__u32 low_level;
	__u32 reserved;
};

struct swv_queue_item {		/* 32 bytes */
	__u32 slot;		/* index of the buffer inside the channel area */
	__u32 length;		/* bytes used */
	__u8 format;		/* 1 FM MPX, 2 DAB logical frame */
	__u8 reserved0;
	__u16 flags;		/* START, END, SUBSTITUTE */
	__u32 sequence;
	__u32 generation;
	__u32 reserved1;	/* zero */
	__u64 emit_time;	/* in units of the clock of the device */
};

struct swv_ch_queue {
	__u32 channel;
	__u32 count;		/* 1 to SWV_QUEUE_MAX; all are taken or none */
	struct swv_queue_item items[SWV_QUEUE_MAX];
};

struct swv_ch_stop {
	__u32 channel;
	__u32 flush;		/* 0 finish what was handed over, 1 drop it */
};

struct swv_ch_status {
	__u32 channel;		/* in */
	__u32 state;
	__u32 cause;
	__u32 producer;
	__u32 consumer;
	__u32 generation;
	__u32 level;
	__u32 low_level;
	__u32 cnt_empty;
	__u32 cnt_late;
	__u32 cnt_generation;
	__u32 cnt_error;
	__u32 last_sequence;
	__u32 cnt_played;
};

struct swv_time {
	__u64 now;
	__u64 pps_time;
	__u32 pps_count;
	__u32 epoch;
	__u32 status;
	__u32 reserved;
	__u64 monotonic_ns;	/* CLOCK_MONOTONIC read together with now */
};

struct swv_reg {
	__u32 offset;		/* of a 32 bit register below the mailboxes */
	__u32 value;		/* out */
};

struct swv_events {
	__u32 irq;		/* accumulated interrupt bits, cleared by this call */
	__u32 channels;		/* one bit per channel */
	__u32 link_down;
	__u32 reserved;
};

struct swv_load_begin {
	__u32 length;		/* bytes of the image, a multiple of 4 */
	__u32 crc32c;
};

struct swv_load_data {
	__u64 data;		/* user pointer */
	__u32 length;		/* bytes, a multiple of 4 */
	__u32 reserved;
};

struct swv_load_status {
	__u32 state;		/* SWV_LOAD_* */
	__u32 cause;
	__u32 received;
	__u32 build_id;
};

#define SWV_IOC_MAGIC		'S'
#define SWV_IOC_INFO		_IOR(SWV_IOC_MAGIC, 0x01, struct swv_info)
#define SWV_IOC_HEARTBEAT	_IOW(SWV_IOC_MAGIC, 0x02, __u32)
#define SWV_IOC_CH_OPEN		_IOW(SWV_IOC_MAGIC, 0x03, struct swv_ch_open)
#define SWV_IOC_CH_QUEUE	_IOW(SWV_IOC_MAGIC, 0x04, struct swv_ch_queue)
#define SWV_IOC_CH_STOP		_IOW(SWV_IOC_MAGIC, 0x05, struct swv_ch_stop)
#define SWV_IOC_CH_STATUS	_IOWR(SWV_IOC_MAGIC, 0x06, struct swv_ch_status)
#define SWV_IOC_TIME		_IOR(SWV_IOC_MAGIC, 0x07, struct swv_time)
#define SWV_IOC_REG_READ	_IOWR(SWV_IOC_MAGIC, 0x08, struct swv_reg)
#define SWV_IOC_EVENTS		_IOR(SWV_IOC_MAGIC, 0x09, struct swv_events)
#define SWV_IOC_LOAD_BEGIN	_IOW(SWV_IOC_MAGIC, 0x10, struct swv_load_begin)
#define SWV_IOC_LOAD_DATA	_IOW(SWV_IOC_MAGIC, 0x11, struct swv_load_data)
#define SWV_IOC_LOAD_END	_IOR(SWV_IOC_MAGIC, 0x12, struct swv_load_status)
#define SWV_IOC_LOAD_ABORT	_IO(SWV_IOC_MAGIC, 0x13)

#endif
