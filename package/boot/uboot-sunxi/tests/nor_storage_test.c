// SPDX-License-Identifier: GPL-2.0+
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <nor_storage.h>

static unsigned char flash[NOR_SIZE];
static unsigned int erases, programs;
static int fail_erase, fail_program, corrupt;

static int read_mem(void *ctx, uint32_t off, size_t len, void *out)
{
	assert(off <= NOR_SIZE && len <= NOR_SIZE - off);
	memcpy(out, flash + off, len);
	if (corrupt && programs)
		((unsigned char *)out)[0] ^= 1;
	return 0;
}

static int erase_mem(void *ctx, uint32_t off, size_t len)
{
	assert(off % NOR_ERASE == 0 && len == NOR_ERASE);
	erases++;
	if (fail_erase)
		return -1;
	memset(flash + off, 0xff, len);
	return 0;
}

static int write_mem(void *ctx, uint32_t off, size_t len, const void *in)
{
	const unsigned char *src = in;
	size_t i;
	programs++;
	if (fail_program)
		return -1;
	for (i = 0; i < len; i++) {
		assert((flash[off + i] & src[i]) == src[i]);
		flash[off + i] &= src[i];
	}
	return 0;
}

int main(void)
{
	unsigned char data[1024], before[1024];
	struct nor_io io = {
		.read = read_mem, .erase = erase_mem, .write = write_mem,
		.scratch = malloc(NOR_ERASE), .verify = malloc(NOR_ERASE),
	};
	uint32_t offset = NOR_ERASE - 512;
	assert(io.scratch && io.verify);
	memset(flash, 0x5a, sizeof(flash));
	memset(data, 0xa5, sizeof(data));
	/* Cross an erase boundary; preserve surrounding data and protected areas. */
	memcpy(before, flash + NOR_BOOT_OFF + offset - sizeof(before), sizeof(before));
	assert(!nor_region_write(&io, NOR_BOOT_OFF, NOR_BOOT_SIZE, offset, sizeof(data), data));
	assert(erases == 2 && programs == 2);
	assert(!memcmp(flash + NOR_BOOT_OFF + offset, data, sizeof(data)));
	assert(!memcmp(flash + NOR_BOOT_OFF + offset - sizeof(before), before, sizeof(before)));
	assert(flash[NOR_BOOT_OFF + offset + sizeof(data)] == 0x5a);
	assert(flash[0] == 0x5a && flash[NOR_ROOT_OFF] == 0x5a);
	/* Identical writes must not wear the chip. */
	assert(!nor_region_write(&io, NOR_BOOT_OFF, NOR_BOOT_SIZE, offset, sizeof(data), data));
	assert(erases == 2);
	/* Last sector and addresses beyond 16 MiB must use the correct region. */
	assert(!nor_region_write(&io, NOR_USER_OFF, NOR_USER_SIZE, NOR_USER_SIZE - 512, 512, data));
	assert(!memcmp(flash + NOR_SIZE - 512, data, 512));
	assert(flash[NOR_USER_OFF - 1] == 0x5a);
	assert(nor_region_write(&io, NOR_USER_OFF, NOR_USER_SIZE, NOR_USER_SIZE - 511, 512, data));
	assert(nor_region_write(&io, NOR_BOOT_OFF, NOR_BOOT_SIZE, UINT64_MAX, 512, data));
	assert(nor_region_write(&io, NOR_ROOT_OFF, NOR_ROOT_SIZE, 0, 512, data));
	assert(nor_region_write(&io, 0, 0x100000, 0, 512, data));
	assert(nor_region_write(&io, NOR_BOOT_OFF, NOR_BOOT_SIZE + NOR_ERASE, 0, 512, data));
	/* Erase, program and verify failures must never be acknowledged. */
	fail_erase = 1;
	assert(nor_region_write(&io, NOR_BOOT_OFF, NOR_BOOT_SIZE, 0, 512, data));
	fail_erase = 0;
	fail_program = 1;
	assert(nor_region_write(&io, NOR_BOOT_OFF, NOR_BOOT_SIZE, 0, 512, data));
	fail_program = 0;
	programs = 0;
	corrupt = 1;
	assert(nor_region_write(&io, NOR_BOOT_OFF, NOR_BOOT_SIZE, 0, 512, data));
	free(io.scratch);
	free(io.verify);
	puts("NOR storage: boundaries, preservation, >16 MiB, wear and failure tests passed");
	return 0;
}
