// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * SYNWAVE - tests/fpga_emulator/guest_test.c
 * Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
 *
 * The only program of a virtual machine with the SIMULATED device: it is its init. It loads the driver, checks it
 * against the device, prints SWV_TEST=PASS or SWV_TEST=FAIL and powers the machine off.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/klog.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "synwave_fpga_uapi.h"
#include "synwave_model.h"

#define DEV		"/dev/synwave0"
#define RELOADS		1000
#define FUZZ_ROUNDS	60000
#define MS		(SWV_TIME_HZ / 1000)

static int failures, checks;
static volatile uint32_t *ctl;
static char pci_dir[300];

#define CHECK(cond) check((cond), #cond, __LINE__)
/* Says where it is, and a step that does not come back ends the run (init dies, the kernel panics, QEMU exits). */
#define STEP(call) do { printf("step %s\n", #call); alarm_at(60); call; } while (0)

static void give_up(int sig)
{
	printf("a step did not end\nSWV_TEST=FAIL\n");
	sync();
	reboot(RB_POWER_OFF);
}

static void alarm_at(unsigned int seconds)
{
	signal(SIGALRM, give_up);
	alarm(seconds);
}

static void check(int ok, const char *what, int line)
{
	checks++;
	if (!ok) {
		failures++;
		printf("FAIL line %d: %s (errno %d)\n", line, what, errno);
	}
}

static uint32_t ctl_get(uint32_t off) { return ctl[off / 4]; }
static void ctl_set(uint32_t off, uint32_t v) { ctl[off / 4] = v; }
static void msleep(unsigned int ms) { usleep(ms * 1000); }

static int load_module(void)
{
	int fd = open("/synwave_fpga.ko", O_RDONLY);
	int err = fd < 0 ? -1 : (int)syscall(SYS_finit_module, fd, "", 0);

	if (fd >= 0)
		close(fd);
	return err;
}

static int unload_module(void)
{
	return (int)syscall(SYS_delete_module, "synwave_fpga", O_NONBLOCK);
}

static int write_file(const char *path, const char *text)
{
	int fd = open(path, O_WRONLY);
	int ok = fd >= 0 && write(fd, text, strlen(text)) == (ssize_t)strlen(text);

	if (fd >= 0)
		close(fd);
	return ok ? 0 : -1;
}

static int find_device(void)
{
	DIR *d = opendir("/sys/bus/pci/devices");
	struct dirent *e;

	while (d && (e = readdir(d))) {
		char path[400], text[16] = "";
		unsigned int vendor = 0, device = 0;
		FILE *f;

		snprintf(path, sizeof(path), "/sys/bus/pci/devices/%s/vendor", e->d_name);
		f = fopen(path, "r");
		if (f) {
			if (fgets(text, sizeof(text), f))
				vendor = strtoul(text, NULL, 16);
			fclose(f);
		}
		snprintf(path, sizeof(path), "/sys/bus/pci/devices/%s/device", e->d_name);
		f = fopen(path, "r");
		if (f) {
			if (fgets(text, sizeof(text), f))
				device = strtoul(text, NULL, 16);
			fclose(f);
		}
		if (vendor == SWV_PCI_VENDOR && device == SWV_PCI_DEVICE) {
			snprintf(pci_dir, sizeof(pci_dir), "/sys/bus/pci/devices/%s", e->d_name);
			closedir(d);
			return 0;
		}
	}
	if (d)
		closedir(d);
	return -1;
}

static int map_ctl(void)
{
	char path[400];
	void *p;
	int fd;

	/* BAR1 is not claimed by the driver; memory decoding has to be on while no driver is bound. */
	snprintf(path, sizeof(path), "%s/enable", pci_dir);
	write_file(path, "1");
	snprintf(path, sizeof(path), "%s/resource1", pci_dir);
	fd = open(path, O_RDWR | O_SYNC);
	if (fd < 0)
		return -1;
	p = mmap(NULL, SWM_CTL_BYTES, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	close(fd);
	if (p == MAP_FAILED)
		return -1;
	ctl = p;
	return 0;
}

static uint64_t now_units(int fd)
{
	struct swv_time t = { 0 };

	CHECK(ioctl(fd, SWV_IOC_TIME, &t) == 0);
	return t.now;
}

static struct swv_ch_status status_of(int fd, unsigned int c)
{
	struct swv_ch_status s = { .channel = c };

	CHECK(ioctl(fd, SWV_IOC_CH_STATUS, &s) == 0);
	return s;
}

static int open_channel(int fd, unsigned int c, unsigned int ring)
{
	struct swv_ch_open o = { .channel = c, .ring_size = ring, .low_level = 1 };

	return ioctl(fd, SWV_IOC_CH_OPEN, &o);
}

static int stop_channel(int fd, unsigned int c)
{
	struct swv_ch_stop s = { .channel = c, .flush = 1 };

	return ioctl(fd, SWV_IOC_CH_STOP, &s);
}

/* count blocks in the slots from first, the first one due at emit */
static struct swv_ch_queue blocks(unsigned int c, unsigned int first, unsigned int count, uint64_t emit)
{
	struct swv_ch_queue q = { .channel = c, .count = count };
	int fm = c < SWV_FM_CHANNELS;
	unsigned int i;

	for (i = 0; i < count; i++) {
		q.items[i].slot = first + i;
		q.items[i].length = fm ? SWV_FM_BLOCK_BYTES : 512;
		q.items[i].format = fm ? SWV_FORMAT_FM : SWV_FORMAT_DAB;
		q.items[i].sequence = 100 + i;
		q.items[i].emit_time = emit + i * (fm ? SWV_FM_BLOCK_UNITS : SWV_DAB_FRAME_UNITS);
	}
	return q;
}

static void test_reload(void)
{
	int i, bad = 0;

	for (i = 0; i < RELOADS; i++) {
		if (load_module() || access(DEV, F_OK) || unload_module()) {
			bad = i + 1;
			break;
		}
	}
	CHECK(bad == 0);
	printf("module loaded and unloaded %d times\n", i);
}

static void test_identity(int fd)
{
	struct swv_info info = { 0 };
	struct swv_reg reg = { .offset = SWV_REG_ID };

	CHECK(ioctl(fd, SWV_IOC_INFO, &info) == 0);
	CHECK(info.id_magic == SWV_ID_MAGIC && info.abi_version == SWV_ABI_VERSION);
	CHECK((info.boot_id_lo || info.boot_id_hi) && info.channels == SWV_CHANNELS);
	CHECK(open(DEV, O_RDWR) < 0 && errno == EBUSY);
	CHECK(ioctl(fd, SWV_IOC_REG_READ, &reg) == 0 && reg.value == SWV_ID_MAGIC);
	reg.offset = SWV_MBOX_TX;
	CHECK(ioctl(fd, SWV_IOC_REG_READ, &reg) < 0 && errno == EINVAL);
	reg.offset = 2;
	CHECK(ioctl(fd, SWV_IOC_REG_READ, &reg) < 0 && errno == EINVAL);
}

static void test_frames(int fd)
{
	uint8_t out[101], in[SWV_FRAME_MAX + 4] = { 0 };
	struct pollfd p = { .fd = fd, .events = POLLIN | POLLOUT };
	struct timespec a, b;
	unsigned int i;
	int nb;

	for (i = 0; i < sizeof(out); i++)
		out[i] = i * 7 + 3;
	CHECK(poll(&p, 1, 0) == 1 && (p.revents & POLLOUT) && !(p.revents & POLLIN));
	CHECK(write(fd, out, sizeof(out)) == sizeof(out));
	CHECK(read(fd, in, sizeof(in)) == sizeof(out) && !memcmp(in, out, sizeof(out)));
	CHECK(write(fd, out, SWV_FRAME_MIN - 1) < 0 && errno == EINVAL);
	CHECK(write(fd, in, SWV_FRAME_MAX + 1) < 0 && errno == EINVAL);
	CHECK(write(fd, out, sizeof(out)) == sizeof(out));
	msleep(20);
	CHECK(read(fd, in, 16) < 0 && errno == EMSGSIZE);
	CHECK(read(fd, in, sizeof(in)) == sizeof(out));

	ctl_set(SWM_CTL_FAULTS, SWM_FAULT_MBOX_STUCK);
	CHECK(write(fd, out, sizeof(out)) == sizeof(out));
	nb = fcntl(fd, F_GETFL);
	fcntl(fd, F_SETFL, nb | O_NONBLOCK);
	CHECK(write(fd, out, sizeof(out)) < 0 && errno == EAGAIN);
	CHECK(read(fd, in, sizeof(in)) < 0 && errno == EAGAIN);
	fcntl(fd, F_SETFL, nb);
	clock_gettime(CLOCK_MONOTONIC, &a);
	CHECK(write(fd, out, sizeof(out)) < 0 && errno == ETIMEDOUT);
	clock_gettime(CLOCK_MONOTONIC, &b);
	CHECK((b.tv_sec - a.tv_sec) * 1000 + (b.tv_nsec - a.tv_nsec) / 1000000 >= 90);
	ctl_set(SWM_CTL_FAULTS, 0);
	CHECK(read(fd, in, sizeof(in)) == sizeof(out));

	/* a lost interrupt: the frame still arrives */
	ctl_set(SWM_CTL_FAULTS, SWM_FAULT_NO_IRQ);
	CHECK(write(fd, out, sizeof(out)) == sizeof(out));
	CHECK(read(fd, in, sizeof(in)) == sizeof(out));
	ctl_set(SWM_CTL_FAULTS, 0);
}

static void test_heartbeat(int fd)
{
	uint32_t beats = ctl_get(SWM_CTL_BEATS), v = 7;

	msleep(200);
	CHECK(ctl_get(SWM_CTL_BEATS) == beats);	/* the driver never beats by itself */
	CHECK(ioctl(fd, SWV_IOC_HEARTBEAT, &v) == 0);
	CHECK(ctl_get(SWM_CTL_BEATS) == beats + 1 && ctl_get(SWM_CTL_BEAT) == 7);
}

static void test_channel(int fd, unsigned int c)
{
	size_t slot = c < SWV_FM_CHANNELS ? SWV_FM_SLOT_BYTES : SWV_DAB_SLOT_BYTES;
	size_t len = c < SWV_FM_CHANNELS ? SWV_FM_BLOCK_BYTES : 512;
	uint8_t *buf = mmap(NULL, slot * SWV_RING_MAX, PROT_READ | PROT_WRITE, MAP_SHARED, fd, (off_t)c * SWV_MMAP_STRIDE);
	struct swv_ch_queue q;
	struct swv_ch_status s, before;
	struct swv_events ev = { 0 };
	uint32_t crc = 0;
	unsigned int i, k;

	CHECK(buf != MAP_FAILED);
	if (buf == MAP_FAILED)
		return;
	for (i = 0; i < 6; i++) {
		for (k = 0; k < len; k++)
			buf[i * slot + k] = (uint8_t)(c * 31 + i * 5 + k);
		crc = swm_crc32c(crc, buf + i * slot, len);
	}
	CHECK(open_channel(fd, c, 8) == 0);
	CHECK(open_channel(fd, c, 8) < 0 && errno == EBUSY);
	ctl_set(SWM_CTL_DATA_CRC, 0);
	before = status_of(fd, c);	/* the counters of the device are never cleared by a flush */
	q = blocks(c, 0, 6, now_units(fd) + 100 * MS);
	q.items[0].flags = SWV_FLAG_START;
	q.items[5].flags = SWV_FLAG_END;
	CHECK(ioctl(fd, SWV_IOC_CH_QUEUE, &q) == 0);
	msleep(400);
	s = status_of(fd, c);
	CHECK(s.cnt_played - before.cnt_played == 6 && s.cnt_late == before.cnt_late && s.cnt_error == before.cnt_error);
	CHECK(s.consumer == 6 && s.state == SWV_CH_OFF && s.last_sequence == 105);
	CHECK(ctl_get(SWM_CTL_DATA_CRC) == crc);	/* the device read exactly what was written */
	CHECK(ioctl(fd, SWV_IOC_EVENTS, &ev) == 0 && (ev.irq & SWV_IRQ_CONSUMED) && (ev.channels & (1U << c)));
	CHECK(stop_channel(fd, c) == 0);
	CHECK(munmap(buf, slot * SWV_RING_MAX) == 0);
}

static void expect_queue_error(int fd, struct swv_ch_queue *q, int error, int line)
{
	int r = ioctl(fd, SWV_IOC_CH_QUEUE, q);

	check(r < 0 && errno == error, "queue refused", line);
}

static void test_channel_faults(int fd)
{
	struct swv_ch_queue q;
	struct swv_ch_status s;
	uint64_t far = now_units(fd) + 3000 * MS;

	q = blocks(0, 0, 1, far);
	expect_queue_error(fd, &q, EBADFD, __LINE__);
	CHECK(open_channel(fd, 3, 8) < 0 && errno == EINVAL);	/* no such channel */
	CHECK(open_channel(fd, 0, 6) < 0 && errno == EINVAL);
	CHECK(open_channel(fd, 0, 4) == 0);
	q = blocks(0, 0, 1, far);
	q.items[0].slot = SWV_RING_MAX;
	expect_queue_error(fd, &q, EINVAL, __LINE__);
	q = blocks(0, 0, 1, far);
	q.items[0].length = 4;
	expect_queue_error(fd, &q, EINVAL, __LINE__);
	q = blocks(0, 0, 1, far);
	q.items[0].format = SWV_FORMAT_DAB;
	expect_queue_error(fd, &q, EINVAL, __LINE__);
	q = blocks(0, 0, 1, far);
	q.items[0].reserved1 = 1;
	expect_queue_error(fd, &q, EINVAL, __LINE__);
	q = blocks(0, 0, 2, far);
	q.items[1].slot = 0;
	expect_queue_error(fd, &q, EINVAL, __LINE__);
	CHECK(status_of(fd, 0).producer == 0);	/* all or none */

	/* a device that takes nothing: the ring fills and its buffers stay its own */
	ctl_set(SWM_CTL_FAULTS, SWM_FAULT_STOPPED);
	q = blocks(0, 0, 4, far);
	CHECK(ioctl(fd, SWV_IOC_CH_QUEUE, &q) == 0);
	q = blocks(0, 4, 1, far);
	expect_queue_error(fd, &q, EAGAIN, __LINE__);
	q = blocks(0, 2, 1, far);
	expect_queue_error(fd, &q, EINVAL, __LINE__);
	ctl_set(SWM_CTL_FAULTS, 0);
	CHECK(stop_channel(fd, 0) == 0);

	CHECK(open_channel(fd, 0, 8) == 0);
	q = blocks(0, 0, 4, now_units(fd) - 500 * MS);
	CHECK(ioctl(fd, SWV_IOC_CH_QUEUE, &q) == 0);
	msleep(50);
	s = status_of(fd, 0);
	CHECK(s.cnt_late == 4 && s.cnt_played == 6 && s.state == SWV_CH_EMPTY && s.cnt_empty == 1);
	q = blocks(0, 4, 1, far);
	q.items[0].generation = 9;
	CHECK(ioctl(fd, SWV_IOC_CH_QUEUE, &q) == 0);
	msleep(30);
	CHECK(status_of(fd, 0).cnt_generation == 1);
	CHECK(stop_channel(fd, 0) == 0);

	CHECK(open_channel(fd, 0, 8) == 0);
	ctl_set(SWM_CTL_FAULTS, SWM_FAULT_DMA_READ);
	q = blocks(0, 0, 1, far);
	CHECK(ioctl(fd, SWV_IOC_CH_QUEUE, &q) == 0);
	msleep(30);
	s = status_of(fd, 0);
	CHECK(s.state == SWV_CH_FAULT && s.cause == SWV_CAUSE_READ);
	ctl_set(SWM_CTL_FAULTS, 0);
	CHECK(stop_channel(fd, 0) == 0);
	CHECK(status_of(fd, 0).state == SWV_CH_OFF);

	CHECK(open_channel(fd, 0, 8) == 0);
	q = blocks(0, 0, 1, now_units(fd) + 4 * SWV_MAX_LEAD_UNITS);
	CHECK(ioctl(fd, SWV_IOC_CH_QUEUE, &q) == 0);
	msleep(30);
	s = status_of(fd, 0);
	CHECK(s.state == SWV_CH_FAULT && s.cause == SWV_CAUSE_TIME);
	CHECK(stop_channel(fd, 0) == 0);
}

static void test_killed_process(void)
{
	pid_t pid;
	int fd, st;

	pid = fork();
	if (pid == 0) {
		fd = open(DEV, O_RDWR);
		if (fd < 0 || open_channel(fd, 1, 8))
			_exit(1);
		kill(getpid(), SIGKILL);
		_exit(2);
	}
	CHECK(waitpid(pid, &st, 0) == pid && WIFSIGNALED(st));
	fd = open(DEV, O_RDWR);
	CHECK(fd >= 0 && status_of(fd, 1).state == SWV_CH_OFF);
	close(fd);
}

static int load_image(int fd, const uint32_t *image, uint32_t bytes, uint32_t crc, struct swv_load_status *out)
{
	struct swv_load_begin b = { .length = bytes, .crc32c = crc };
	uint32_t done = 0;

	if (ioctl(fd, SWV_IOC_LOAD_BEGIN, &b))
		return -1;
	while (done < bytes) {
		struct swv_load_data d = { .data = (uintptr_t)image + done, .length = bytes - done > 4096 ? 4096 : bytes - done };

		if (ioctl(fd, SWV_IOC_LOAD_DATA, &d))
			return -1;
		done += d.length;
	}
	return ioctl(fd, SWV_IOC_LOAD_END, out);
}

static void test_loading(int fd)
{
	static uint32_t image[5000];
	struct swv_load_begin b = { .length = 16, .crc32c = 0 };
	struct swv_load_data d = { .data = (uintptr_t)image, .length = 16 };
	struct swv_load_status out = { 0 };
	struct swv_info before = { 0 }, after = { 0 };
	uint32_t loads = ctl_get(SWM_CTL_LOADS), crc;
	unsigned int i;

	for (i = 0; i < 5000; i++)
		image[i] = 0x52000000U + i * 2654435761U * (i != 0);
	crc = swm_crc32c(0, image, sizeof(image));
	CHECK(ioctl(fd, SWV_IOC_LOAD_DATA, &d) < 0 && errno == EBADFD);
	CHECK(open_channel(fd, 0, 8) == 0);
	CHECK(ioctl(fd, SWV_IOC_LOAD_BEGIN, &b) < 0 && errno == EBUSY);
	CHECK(stop_channel(fd, 0) == 0);
	ctl_set(SWM_CTL_FAULTS, SWM_FAULT_ARMED);
	CHECK(ioctl(fd, SWV_IOC_LOAD_BEGIN, &b) < 0 && errno == EPERM);
	ctl_set(SWM_CTL_FAULTS, 0);

	CHECK(ioctl(fd, SWV_IOC_INFO, &before) == 0);
	CHECK(load_image(fd, image, sizeof(image), crc ^ 1, &out) == 0);
	CHECK(out.state == SWV_LOAD_ERROR && out.build_id == before.build_id && ctl_get(SWM_CTL_LOADS) == loads);
	CHECK(load_image(fd, image, sizeof(image), crc, &out) == 0);
	CHECK(out.state == SWV_LOAD_DONE && out.build_id == 0x52000000U && out.received == sizeof(image));
	CHECK(ioctl(fd, SWV_IOC_INFO, &after) == 0);
	CHECK(ctl_get(SWM_CTL_LOADS) == loads + 1 && after.build_id == 0x52000000U);
	CHECK((after.boot_id_lo || after.boot_id_hi) &&
	      (after.boot_id_lo != before.boot_id_lo || after.boot_id_hi != before.boot_id_hi));
	test_channel(fd, 0);	/* the new configuration works */

	b.length = sizeof(image);
	CHECK(ioctl(fd, SWV_IOC_LOAD_BEGIN, &b) == 0);
	CHECK(open_channel(fd, 0, 8) < 0 && errno == EBUSY);
	CHECK(ioctl(fd, SWV_IOC_LOAD_ABORT) == 0);
	CHECK(open_channel(fd, 0, 8) == 0);
	CHECK(stop_channel(fd, 0) == 0);
}

static void test_fuzz(int fd)
{
	static const unsigned long commands[] = {
		SWV_IOC_INFO, SWV_IOC_HEARTBEAT, SWV_IOC_CH_OPEN, SWV_IOC_CH_QUEUE, SWV_IOC_CH_STOP, SWV_IOC_CH_STATUS,
		SWV_IOC_TIME, SWV_IOC_REG_READ, SWV_IOC_EVENTS, SWV_IOC_LOAD_BEGIN, SWV_IOC_LOAD_DATA, SWV_IOC_LOAD_END,
		SWV_IOC_LOAD_ABORT,
	};
	static uint8_t arg[1024];
	int flags = fcntl(fd, F_GETFL);
	unsigned int i, k, c;
	uint64_t now = now_units(fd);

	fcntl(fd, F_SETFL, flags | O_NONBLOCK);
	srand(1);
	for (i = 0; i < FUZZ_ROUNDS; i++) {
		unsigned long cmd = commands[rand() % (sizeof(commands) / sizeof(commands[0]))];

		for (k = 0; k < sizeof(arg); k++)
			arg[k] = rand() % 3 ? rand() % 8 : rand();
		if (rand() % 2 && cmd == SWV_IOC_CH_QUEUE) {	/* half of them plausible, to get further in */
			struct swv_ch_queue q = blocks(rand() % SWV_CHANNELS, rand() % 20, 1 + rand() % 4, now + rand() % 100000);

			q.items[0].flags = rand() % 16;
			memcpy(arg, &q, sizeof(q));
		}
		if (rand() % 2 && cmd == SWV_IOC_CH_OPEN) {
			struct swv_ch_open o = { .channel = rand() % SWV_CHANNELS, .ring_size = 1U << (rand() % 7) };

			memcpy(arg, &o, sizeof(o));
		}
		if (rand() % 50 == 0)
			ioctl(fd, rand(), arg);
		else
			ioctl(fd, cmd, rand() % 40 ? (void *)arg : (void *)(uintptr_t)rand());
		if (i % 7 == 0) {
			ssize_t n = write(fd, arg, rand() % (SWV_FRAME_MAX + 100) % (sizeof(arg) + 1));

			n = read(fd, arg, rand() % sizeof(arg));
			(void)n;
		}
		if (i % 101 == 0) {
			size_t size = 4096UL << (rand() % 8);
			void *p = mmap(NULL, size, PROT_READ, MAP_SHARED, fd,
				       (off_t)(rand() % 10) * SWV_MMAP_STRIDE + (rand() % 3) * 4096);

			if (p != MAP_FAILED)
				munmap(p, size);	/* a mapping left behind would keep the device open */
		}
	}
	fcntl(fd, F_SETFL, flags);
	ioctl(fd, SWV_IOC_LOAD_ABORT);
	for (c = 0; c < SWV_CHANNELS; c++)
		stop_channel(fd, c);
	while (!(fcntl(fd, F_SETFL, flags | O_NONBLOCK)) && read(fd, arg, sizeof(arg)) > 0)
		;
	fcntl(fd, F_SETFL, flags);
	printf("%d random calls\n", FUZZ_ROUNDS);
}

static void test_link_down(void)
{
	int fd = open(DEV, O_RDWR);
	struct swv_info info;

	CHECK(fd >= 0);
	ctl_set(SWM_CTL_FAULTS, SWM_FAULT_LINK_DOWN);
	CHECK(ioctl(fd, SWV_IOC_INFO, &info) < 0 && errno == ENODEV);
	ctl_set(SWM_CTL_FAULTS, 0);
	CHECK(ioctl(fd, SWV_IOC_INFO, &info) < 0 && errno == ENODEV);	/* it does not come back by itself */
	close(fd);
	CHECK(unload_module() == 0 && load_module() == 0);
}

static void test_hot_remove(void)
{
	int fd = open(DEV, O_RDWR), st;
	uint8_t *buf;
	struct swv_info info;
	char path[400];
	pid_t pid;

	CHECK(fd >= 0 && open_channel(fd, 0, 8) == 0);
	buf = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	CHECK(buf != MAP_FAILED);
	if (buf == MAP_FAILED)
		return;
	buf[0] = 1;
	snprintf(path, sizeof(path), "%s/remove", pci_dir);
	CHECK(write_file(path, "1") == 0);
	CHECK(ioctl(fd, SWV_IOC_INFO, &info) < 0 && errno == ENODEV);
	CHECK(write(fd, path, 64) < 0 && errno == ENODEV);
	pid = fork();
	if (pid == 0) {
		volatile uint8_t *p = buf;

		p[0] = 2;	/* the pages are gone: SIGBUS, never a write to freed memory */
		_exit(0);
	}
	CHECK(waitpid(pid, &st, 0) == pid && WIFSIGNALED(st) && WTERMSIG(st) == SIGBUS);
	CHECK(munmap(buf, 4096) == 0 && close(fd) == 0);
	CHECK(write_file("/sys/bus/pci/rescan", "1") == 0);
	msleep(200);
	CHECK(map_ctl() == 0);	/* the test window may be at another address now */
	fd = open(DEV, O_RDWR);
	CHECK(fd >= 0);
	test_channel(fd, 0);
	close(fd);
}

static void check_kernel_log(void)
{
	static const char *const bad[] = { "WARNING:", "BUG:", "Oops", "Call Trace", "general protection" };
	int size = klogctl(10, NULL, 0), n;
	char *log = malloc(size + 1);
	unsigned int i;

	n = klogctl(3, log, size);
	CHECK(n > 0);
	log[n > 0 ? n : 0] = 0;
	for (i = 0; i < sizeof(bad) / sizeof(bad[0]); i++)
		if (strstr(log, bad[i])) {
			check(0, bad[i], __LINE__);
			printf("%s\n", strstr(log, bad[i]));
		}
	free(log);
}

int main(void)
{
	int fd;

	setvbuf(stdout, NULL, _IONBF, 0);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	mount("devtmpfs", "/dev", "devtmpfs", 0, NULL);
	printf("SIMULATED device: nothing here is a reading of hardware\n");
	if (find_device() || map_ctl()) {
		check(0, "emulated device found", __LINE__);
	} else {
		test_reload();
		CHECK(load_module() == 0);
		fd = open(DEV, O_RDWR);
		CHECK(fd >= 0);
		STEP(test_identity(fd));
		STEP(test_frames(fd));
		STEP(test_heartbeat(fd));
		STEP(test_channel(fd, 0));
		STEP(test_channel(fd, SWV_DAB_FIRST));
		STEP(test_channel_faults(fd));
		STEP(test_loading(fd));
		STEP(test_fuzz(fd));
		close(fd);
		STEP(test_killed_process());
		STEP(test_link_down());
		STEP(test_hot_remove());
		CHECK(unload_module() == 0);
		check_kernel_log();
	}
	printf("%d checks, %d failed\n", checks, failures);
	printf(failures ? "SWV_TEST=FAIL\n" : "SWV_TEST=PASS\n");
	sync();
	reboot(RB_POWER_OFF);
	return 1;
}
