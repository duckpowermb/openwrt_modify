/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef LICHEE_NOR_STORAGE_H
#define LICHEE_NOR_STORAGE_H

/* Kept independent of U-Boot so the erase/program contract can be tested. */
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define NOR_SIZE       0x2000000U
#define NOR_ERASE      0x10000U
#define NOR_BOOT_OFF   0x120000U
#define NOR_BOOT_SIZE  0x600000U
#define NOR_ROOT_OFF   0x720000U
#define NOR_ROOT_SIZE  0x800000U
#define NOR_USER_OFF   0xf20000U
#define NOR_USER_SIZE  (NOR_SIZE - NOR_USER_OFF)

struct nor_io {
	void *ctx;
	int (*read)(void *, uint32_t, size_t, void *);
	int (*erase)(void *, uint32_t, size_t);
	int (*write)(void *, uint32_t, size_t, const void *);
	unsigned char *scratch; /* NOR_ERASE bytes */
	unsigned char *verify;  /* NOR_ERASE bytes */
};

static inline int nor_region_valid(uint32_t base, uint32_t size)
{
	return (base == NOR_BOOT_OFF && size == NOR_BOOT_SIZE) ||
	       (base == NOR_USER_OFF && size == NOR_USER_SIZE);
}

static inline int nor_range_valid(uint32_t base, uint32_t size,
				 uint64_t offset, uint64_t len)
{
	return nor_region_valid(base, size) && offset <= size && len <= size - offset;
}

/* Synchronous write-through: every modified erase block is verified. */
static inline int nor_region_write(struct nor_io *io, uint32_t base, uint32_t size,
				   uint64_t offset, size_t len, const void *data)
{
	const unsigned char *src = data;
	uint32_t pos, block, within;
	size_t count;

	if (!nor_range_valid(base, size, offset, len))
		return -1;
	pos = base + offset;
	while (len) {
		block = pos & ~(NOR_ERASE - 1U);
		within = pos - block;
		count = NOR_ERASE - within;
		if (count > len)
			count = len;
		if (io->read(io->ctx, block, NOR_ERASE, io->scratch))
			return -1;
		if (memcmp(io->scratch + within, src, count)) {
			memcpy(io->scratch + within, src, count);
			if (io->erase(io->ctx, block, NOR_ERASE) ||
			    io->write(io->ctx, block, NOR_ERASE, io->scratch) ||
			    io->read(io->ctx, block, NOR_ERASE, io->verify) ||
			    memcmp(io->scratch, io->verify, NOR_ERASE))
				return -1;
		}
		pos += count;
		src += count;
		len -= count;
	}
	return 0;
}
#endif
