# SYNWAVE - tools/kernel/Makefile
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
#
# Builds synwave_fpga.ko against the headers of a kernel:
#   make KDIR=/lib/modules/$(uname -r)/build [SWV_MAP=/path/to/the/private/map.h]
# Without SWV_MAP it is built with the invented example map and binds only to the emulated device.
ifneq ($(KERNELRELEASE),)
obj-m := synwave_fpga.o
ifneq ($(SWV_MAP),)
ccflags-y += -DSWV_MAP_FILE='"$(SWV_MAP)"'
endif
else
KDIR ?= /lib/modules/$(shell uname -r)/build

modules:
	$(MAKE) -C $(KDIR) M=$(CURDIR) modules

clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean

.PHONY: modules clean
endif
