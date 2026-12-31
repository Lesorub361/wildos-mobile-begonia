# SPDX-License-Identifier: GPL-2.0-only
KDIR ?= /lib/modules/$(shell uname -r)/build
PWD  := $(shell pwd)

# Default to building as an out-of-tree module when invoked directly.
obj-m += mtk_eccci.o
mtk_eccci-y := mtk_eccci_main.o md1img_parser.o

all: modules

modules:
	$(MAKE) -C $(KDIR) M=$(PWD) CONFIG_MTK_ECCCI_PROBE=m modules

clean:
	$(MAKE) -C $(KDIR) M=$(PWD) clean
	rm -f tools/md1img_dump

test-userspace: tools/md1img_dump
	./tools/md1img_dump --self-test

tools/md1img_dump: tools/md1img_dump.c md1img_parser.c mtk_eccci.h
	$(CC) -O2 -Wall -Wextra -Werror -I. -o $@ tools/md1img_dump.c md1img_parser.c

.PHONY: all modules clean test-userspace
