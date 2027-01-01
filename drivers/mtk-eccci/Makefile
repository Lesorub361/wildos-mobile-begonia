# SPDX-License-Identifier: GPL-2.0-only
KDIR ?= /lib/modules/$(shell uname -r)/build
PWD  := $(shell pwd)

# Default to building as an out-of-tree module when invoked directly.
obj-m += mtk_eccci.o omnipha/mtk-at-bridge.o
mtk_eccci-y := mtk_eccci_main.o md1img_parser.o ccci_shm.o ccci_hif_ccif.o ccci_md_load.o ccci_ccism.o

all: modules

modules:
	$(MAKE) -C $(KDIR) M=$(PWD) CONFIG_MTK_ECCCI_PROBE=m modules

clean:
	$(MAKE) -C $(KDIR) M=$(PWD) clean
	rm -f tools/md1img_dump tools/ccci_shm_test

test-userspace: tools/md1img_dump tools/ccci_shm_test
	./tools/md1img_dump --self-test
	./tools/ccci_shm_test

tools/md1img_dump: tools/md1img_dump.c md1img_parser.c mtk_eccci.h
	$(CC) -O2 -Wall -Wextra -Werror -I. -o $@ tools/md1img_dump.c md1img_parser.c

tools/ccci_shm_test: tools/ccci_shm_test.c ccci_shm.c ccci_shm.h
	$(CC) -O2 -Wall -Wextra -Werror -I. -o $@ tools/ccci_shm_test.c ccci_shm.c

.PHONY: all modules clean test-userspace
