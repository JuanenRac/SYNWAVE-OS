// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * SYNWAVE - tests/fpga_emulator/synwave_qemu.c
 * Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
 *
 * The SIMULATED signal FPGA as a PCI device of QEMU (-device synwave-fpga): BAR0 is the device, BAR1 the test window.
 * All it does is in synwave_model.c. Built into QEMU by build_qemu.sh.
 */
#include "qemu/osdep.h"
#include "qemu/module.h"
#include "qemu/timer.h"
#include "qapi/error.h"
#include "hw/pci/msi.h"
#include "hw/pci/pci_device.h"

#include "synwave_model.h"

#define TYPE_SYNWAVE_FPGA "synwave-fpga"
OBJECT_DECLARE_SIMPLE_TYPE(SynwaveState, SYNWAVE_FPGA)

struct SynwaveState {
    PCIDevice parent_obj;
    MemoryRegion bar0;
    MemoryRegion bar1;
    QEMUTimer *timer;
    struct swm model;
};

static uint64_t synwave_now(void)
{
    return qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) / (1000000000ULL / SWV_TIME_HZ);
}

static bool synwave_dma_read(void *opaque, uint64_t addr, void *to, size_t len)
{
    SynwaveState *s = opaque;

    return pci_dma_read(&s->parent_obj, addr, to, len) == MEMTX_OK;
}

static void synwave_raise(void *opaque)
{
    SynwaveState *s = opaque;

    if (msi_enabled(&s->parent_obj)) {
        msi_notify(&s->parent_obj, 0);
    }
}

static void synwave_timer(void *opaque)
{
    SynwaveState *s = opaque;

    swm_tick(&s->model, synwave_now());
    timer_mod(s->timer, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) + 1);
}

static uint64_t synwave_read(void *opaque, hwaddr addr, unsigned size)
{
    SynwaveState *s = opaque;

    s->model.now = synwave_now();
    return swm_read(&s->model, addr);
}

static void synwave_write(void *opaque, hwaddr addr, uint64_t value, unsigned size)
{
    SynwaveState *s = opaque;

    s->model.now = synwave_now();
    swm_write(&s->model, addr, value);
}

static uint64_t synwave_ctl_read(void *opaque, hwaddr addr, unsigned size)
{
    SynwaveState *s = opaque;

    return swm_ctl_read(&s->model, addr);
}

static void synwave_ctl_write(void *opaque, hwaddr addr, uint64_t value, unsigned size)
{
    SynwaveState *s = opaque;

    swm_ctl_write(&s->model, addr, value);
}

static const MemoryRegionOps synwave_ops = {
    .read = synwave_read,
    .write = synwave_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static const MemoryRegionOps synwave_ctl_ops = {
    .read = synwave_ctl_read,
    .write = synwave_ctl_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static void synwave_realize(PCIDevice *pdev, Error **errp)
{
    SynwaveState *s = SYNWAVE_FPGA(pdev);
    const struct swm_host host = { .opaque = s, .dma_read = synwave_dma_read, .raise_irq = synwave_raise };

    if (msi_init(pdev, 0, 1, true, false, errp)) {
        return;
    }
    swm_init(&s->model, &host);
    memory_region_init_io(&s->bar0, OBJECT(s), &synwave_ops, s, "synwave-bar0", SWV_BAR0_BYTES);
    memory_region_init_io(&s->bar1, OBJECT(s), &synwave_ctl_ops, s, "synwave-bar1", SWM_CTL_BYTES);
    pci_register_bar(pdev, 0, PCI_BASE_ADDRESS_SPACE_MEMORY, &s->bar0);
    pci_register_bar(pdev, 1, PCI_BASE_ADDRESS_SPACE_MEMORY, &s->bar1);
    s->timer = timer_new_ms(QEMU_CLOCK_VIRTUAL, synwave_timer, s);
    timer_mod(s->timer, qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) + 1);
}

static void synwave_exit(PCIDevice *pdev)
{
    SynwaveState *s = SYNWAVE_FPGA(pdev);

    timer_free(s->timer);
    msi_uninit(pdev);
}

static void synwave_class_init(ObjectClass *klass, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(klass);
    PCIDeviceClass *k = PCI_DEVICE_CLASS(klass);

    k->realize = synwave_realize;
    k->exit = synwave_exit;
    k->vendor_id = SWV_PCI_VENDOR;
    k->device_id = SWV_PCI_DEVICE;
    k->class_id = PCI_CLASS_OTHERS;
    set_bit(DEVICE_CATEGORY_MISC, dc->categories);
}

static const TypeInfo synwave_info = {
    .name = TYPE_SYNWAVE_FPGA,
    .parent = TYPE_PCI_DEVICE,
    .instance_size = sizeof(SynwaveState),
    .class_init = synwave_class_init,
    .interfaces = (InterfaceInfo[]) { { INTERFACE_CONVENTIONAL_PCI_DEVICE }, { } },
};

static void synwave_register_types(void)
{
    type_register_static(&synwave_info);
}

type_init(synwave_register_types)
