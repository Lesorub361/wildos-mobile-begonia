// SPDX-License-Identifier: GPL-2.0-only
/*
 * Userspace MTK_IMG_HDR dump tool and self-test harness.
 * Reuses the exact same md1img_parser.c as the kernel module.
 */

#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "mtk_eccci.h"

static void put_le32(uint8_t *p, uint32_t v)
{
	p[0] = (uint8_t)(v & 0xffU);
	p[1] = (uint8_t)((v >> 8) & 0xffU);
	p[2] = (uint8_t)((v >> 16) & 0xffU);
	p[3] = (uint8_t)((v >> 24) & 0xffU);
}

static void build_hdr(uint8_t *hdr, const char *name, uint32_t dsize,
		      uint32_t img_type, uint32_t img_list_end,
		      uint32_t align_size, uint32_t ext_magic)
{
	memset(hdr, 0, MTK_IMG_HDR_SIZE);
	put_le32(hdr + 0, MTK_IMG_HDR_MAGIC);
	put_le32(hdr + 4, dsize);
	strncpy((char *)(hdr + 8), name, MTK_IMG_HDR_NAME_LEN);
	put_le32(hdr + 48, ext_magic);
	put_le32(hdr + 52, MTK_IMG_HDR_SIZE);
	put_le32(hdr + 60, img_type);
	put_le32(hdr + 64, img_list_end);
	put_le32(hdr + 68, align_size);
}

static int run_self_test(void)
{
	uint8_t hdr[MTK_IMG_HDR_SIZE];
	struct eccci_md_section sec;
	uint64_t next = 0;
	int rc;

	/* 1. Valid md1rom header */
	build_hdr(hdr, "md1rom", 0x018b2610U, 0x0, 0, 16, MTK_IMG_HDR_EXT_MAGIC);
	rc = eccci_parse_single_hdr(hdr, sizeof(hdr), 0, 157286400ULL, &sec, &next);
	if (rc != 0 || strcmp(sec.name, "md1rom") != 0 || sec.is_cert ||
	    sec.size != 0x018b2610ULL || next != 0x018b2810ULL) {
		fprintf(stderr, "FAIL: valid md1rom test (rc=%d next=0x%llx name=%s)\n",
			rc, (unsigned long long)next, sec.name);
		return 1;
	}

	/* 2. Valid cert1 header marked last */
	build_hdr(hdr, "cert1", 1709U, 0x1, 1, 16, MTK_IMG_HDR_EXT_MAGIC);
	rc = eccci_parse_single_hdr(hdr, sizeof(hdr), 0x018b2810ULL, 157286400ULL, &sec, &next);
	if (rc != 0 || !sec.is_cert || !sec.is_last) {
		fprintf(stderr, "FAIL: cert1 test (rc=%d is_cert=%d is_last=%d)\n",
			rc, sec.is_cert, sec.is_last);
		return 1;
	}

	/* 3. Bad magic cleanly returns -ENOENT */
	memset(hdr, 0, sizeof(hdr));
	rc = eccci_parse_single_hdr(hdr, sizeof(hdr), 0, 1024, &sec, &next);
	if (rc != -ENOENT) {
		fprintf(stderr, "FAIL: bad magic test (rc=%d)\n", rc);
		return 1;
	}

	/* 4. Truncated payload returns -EOVERFLOW */
	build_hdr(hdr, "md1dsp", 4096U, 0, 0, 16, MTK_IMG_HDR_EXT_MAGIC);
	rc = eccci_parse_single_hdr(hdr, sizeof(hdr), 0, 1024, &sec, &next);
	if (rc != -EOVERFLOW) {
		fprintf(stderr, "FAIL: truncated payload test (rc=%d)\n", rc);
		return 1;
	}

	/* 5. Non-power-of-two align_size rejected with -EINVAL */
	build_hdr(hdr, "bad_align", 64U, 0, 0, 13, MTK_IMG_HDR_EXT_MAGIC);
	rc = eccci_parse_single_hdr(hdr, sizeof(hdr), 0, 4096, &sec, &next);
	if (rc != -EINVAL) {
		fprintf(stderr, "FAIL: bad align test (rc=%d)\n", rc);
		return 1;
	}

	/* 6. Unsanitized characters in name replaced with '?' */
	build_hdr(hdr, "md\x01rom", 64U, 0, 0, 16, MTK_IMG_HDR_EXT_MAGIC);
	rc = eccci_parse_single_hdr(hdr, sizeof(hdr), 0, 4096, &sec, &next);
	if (rc != 0 || strcmp(sec.name, "md?rom") != 0) {
		fprintf(stderr, "FAIL: name sanitize test (rc=%d name=%s)\n", rc, sec.name);
		return 1;
	}

	printf("PASS: all 6 md1img parser self-tests passed\n");
	return 0;
}

static int dump_file(const char *path)
{
	FILE *fp;
	uint8_t hdr[MTK_IMG_HDR_SIZE];
	uint64_t file_size, pos = 0, next = 0;
	uint32_t idx = 0;

	fp = fopen(path, "rb");
	if (!fp) {
		perror(path);
		return 1;
	}

	if (fseeko(fp, 0, SEEK_END) != 0) {
		perror("fseeko");
		fclose(fp);
		return 1;
	}
	file_size = (uint64_t)ftello(fp);
	if (fseeko(fp, 0, SEEK_SET) != 0) {
		perror("fseeko");
		fclose(fp);
		return 1;
	}

	printf("idx\toffset\tdata_offset\tsize\tcert\tname\n");
	while (idx < ECCCI_MAX_SECTIONS && pos + MTK_IMG_HDR_SIZE <= file_size) {
		struct eccci_md_section sec;
		int rc;

		if (fseeko(fp, (off_t)pos, SEEK_SET) != 0)
			break;
		if (fread(hdr, 1, sizeof(hdr), fp) != sizeof(hdr))
			break;

		rc = eccci_parse_single_hdr(hdr, sizeof(hdr), pos, file_size, &sec, &next);
		if (rc == -ENOENT)
			break;
		if (rc < 0) {
			fprintf(stderr, "stop at 0x%llx: err %d\n",
				(unsigned long long)pos, rc);
			fclose(fp);
			return 1;
		}

		printf("%u\t0x%08llx\t0x%08llx\t0x%08llx\t%s\t%s\n",
		       idx,
		       (unsigned long long)sec.offset,
		       (unsigned long long)sec.data_offset,
		       (unsigned long long)sec.size,
		       sec.is_cert ? "yes" : "no",
		       sec.name);

		idx++;
		if (sec.is_last)
			break;
		pos = next;
	}

	fclose(fp);
	return 0;
}

int main(int argc, char **argv)
{
	if (argc == 2 && strcmp(argv[1], "--self-test") == 0)
		return run_self_test();
	if (argc == 2)
		return dump_file(argv[1]);

	fprintf(stderr, "Usage: %s --self-test | <md1img_path>\n", argv[0]);
	return 2;
}
