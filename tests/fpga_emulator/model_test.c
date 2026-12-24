// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * SYNWAVE - tests/fpga_emulator/model_test.c
 * Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
 *
 * Host test of the SIMULATED device, without a virtual machine: each descriptor rule one by one, the counters across
 * 2^32 and random register accesses with random memory (run with the sanitizers).
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "synwave_model.h"

#define RING	0x1000
#define DATA	0x4000
#define MEM	0x20000

static uint8_t mem[MEM];
static int irqs, failures;

#define CHECK(c) do { if (!(c)) { failures++; printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)

static bool dma_read(void *o, uint64_t addr, void *to, size_t len)
{
	if (addr >= MEM || len > MEM - addr)
		return false;
	memcpy(to, mem + addr, len);
	return true;
}

static void raise_irq(void *o)
{
	irqs++;
}

static void put32(uint32_t at, uint32_t v)
{
	int i;

	for (i = 0; i < 4; i++)
		mem[at + i] = v >> (8 * i);
}

static uint32_t reg(unsigned int c, uint32_t r)
{
	return SWV_CH_BASE + SWV_CH_STRIDE * c + r;
}

static void descriptor(uint32_t at, uint64_t addr, uint32_t len, uint32_t word, uint32_t seq, uint64_t emit)
{
	uint32_t p = RING + at * SWV_DESC_BYTES;

	put32(p, addr);
	put32(p + 4, addr >> 32);
	put32(p + 8, len);
	put32(p + 12, word);
	put32(p + 16, seq);
	put32(p + 20, 0);
	put32(p + 24, emit);
	put32(p + 28, emit >> 32);
}

static void start(struct swm *m, unsigned int c)
{
	const struct swm_host host = { NULL, dma_read, raise_irq };

	swm_init(m, &host);
	swm_tick(m, 1000000);
	swm_write(m, reg(c, SWV_CH_RING_LO), RING);
	swm_write(m, reg(c, SWV_CH_RING_SIZE), 8);
	swm_write(m, reg(c, SWV_CH_CTRL), SWV_CTRL_ENABLE);
}

static void one(uint64_t addr, uint32_t len, uint32_t word, uint64_t emit, uint32_t cause)
{
	struct swm m;

	start(&m, 0);
	descriptor(0, addr, len, word, 1, emit);
	swm_write(&m, reg(0, SWV_CH_PRODUCER), 1);
	swm_tick(&m, 1000001);
	CHECK(swm_read(&m, reg(0, SWV_CH_STATE)) >> 8 == cause);
	CHECK(!cause || (swm_read(&m, reg(0, SWV_CH_STATE)) & 0xff) == SWV_CH_FAULT);
	CHECK(!cause == (m.dma_bytes != 0));	/* a bad descriptor causes no read of data */
}

int main(void)
{
	const uint32_t ok = SWV_FORMAT_FM << 8;
	struct swm m;
	uint32_t i;

	CHECK(swm_crc32c(0, "123456789", 9) == 0xe3069283U);
	one(DATA, SWV_FM_BLOCK_BYTES, ok, 1100000, SWV_CAUSE_NONE);
	one(DATA + 4, SWV_FM_BLOCK_BYTES, ok, 1100000, SWV_CAUSE_ALIGN);
	one(8192 * 3 - 64, SWV_FM_BLOCK_BYTES, ok, 1100000, SWV_CAUSE_ALIGN);
	one(DATA, SWV_FM_BLOCK_BYTES - 4, ok, 1100000, SWV_CAUSE_LENGTH);
	one(DATA, SWV_FM_BLOCK_BYTES, ok | 1, 1100000, SWV_CAUSE_CHANNEL);
	one(DATA, SWV_FM_BLOCK_BYTES, SWV_FORMAT_DAB << 8, 1100000, SWV_CAUSE_FORMAT);
	one(DATA, SWV_FM_BLOCK_BYTES, ok | 8U << 16, 1100000, SWV_CAUSE_RESERVED);
	one(DATA, SWV_FM_BLOCK_BYTES, ok, 1000002 + SWV_MAX_LEAD_UNITS + 10, SWV_CAUSE_TIME);
	one(MEM, SWV_FM_BLOCK_BYTES, ok, 1100000, SWV_CAUSE_READ);

	/* more handed over than the ring holds */
	start(&m, 0);
	swm_write(&m, reg(0, SWV_CH_PRODUCER), 9);
	CHECK(swm_read(&m, reg(0, SWV_CH_STATE)) == (SWV_CH_FAULT | SWV_CAUSE_OVERRUN << 8));

	/* PRODUCER and CONSUMER cross 2^32 without loss or repeat */
	start(&m, 0);
	m.ch[0].producer = m.ch[0].consumer = 0xfffffffeU;
	for (i = 0; i < 6; i++)
		descriptor((0xfffffffeU + i) & 7, DATA, SWV_FM_BLOCK_BYTES, ok, 0xfffffffdU + i, 1100000 + i * SWV_FM_BLOCK_UNITS);
	swm_write(&m, reg(0, SWV_CH_PRODUCER), 4);
	for (i = 0; i < 400; i++)
		swm_tick(&m, 1000000 + i * 1000);
	CHECK(swm_read(&m, reg(0, SWV_CH_CONSUMER)) == 4 && m.ch[0].cnt_played == 6 && m.ch[0].last_sequence == 2);
	CHECK(m.ch[0].state == SWV_CH_EMPTY && m.ch[0].cnt_empty == 1 && !m.ch[0].cnt_late);

	/* the first block waits for the start level, unless the run ends before it */
	start(&m, 0);
	descriptor(0, DATA, SWV_FM_BLOCK_BYTES, ok, 1, 1000500);
	swm_write(&m, reg(0, SWV_CH_PRODUCER), 1);
	swm_tick(&m, 1001000);
	CHECK(m.ch[0].state == SWV_CH_FILL && !m.ch[0].cnt_played);
	start(&m, 0);
	descriptor(0, DATA, SWV_FM_BLOCK_BYTES, ok | SWV_FLAG_END << 16, 1, 1000500);
	swm_write(&m, reg(0, SWV_CH_PRODUCER), 1);
	swm_tick(&m, 1001000);
	CHECK(m.ch[0].state == SWV_CH_OFF && m.ch[0].cnt_played == 1);

	/* the identity of a configuration is written once */
	swm_write(&m, SWV_REG_BOOT_LO, 1);
	swm_write(&m, SWV_REG_BOOT_HI, 2);
	swm_write(&m, SWV_REG_BOOT_LO, 3);
	CHECK(swm_read(&m, SWV_REG_BOOT_LO) == 1);

	/* nothing written to any register can arm or unmute */
	start(&m, 0);
	srand(7);
	for (i = 0; i < 400000; i++) {
		uint32_t offset = (rand() % (SWV_BAR0_BYTES / 4)) * 4;
		uint32_t value = rand() % 3 ? (uint32_t)rand() % 16 : (uint32_t)rand() * 2654435761U;

		if (rand() % 2)
			offset = SWV_CH_BASE + (rand() % (SWV_CH_STRIDE * SWV_CHANNELS / 4)) * 4;
		if (rand() % 3 == 0)
			swm_read(&m, offset);
		else
			swm_write(&m, offset, value);
		if (i % 13 == 0)
			swm_tick(&m, m.now + rand() % 5000);
		if (i % 97 == 0)
			mem[rand() % MEM] = rand();
		if (swm_read(&m, SWV_REG_STATUS) != SWV_STATUS_MUTED) {
			CHECK(0);
			break;
		}
	}
	printf(failures ? "MODEL_TEST=FAIL\n" : "MODEL_TEST=PASS\n");
	return failures != 0;
}
