// SPDX-License-Identifier: GPL-2.0+
/* LicheePi Zero, MX25L25635E: boot FIT, with optional USB FAT maintenance. */
#include <blk.h>
#include <blkmap.h>
#include <command.h>
#include <console.h>
#include <dm.h>
#include <dm/device-internal.h>
#include <env.h>
#include <fs.h>
#include <g_dnl.h>
#include <malloc.h>
#include <spi.h>
#include <spi_flash.h>
#include <usb.h>
#include <usb_mass_storage.h>
#include <watchdog.h>
#include <nor_storage.h>

static struct spi_flash *flash;
static struct nor_io io;

/* This chip uses mode switching, not dedicated four-byte opcodes. Keep it
 * in three-byte mode between transactions so the Boot ROM can read it. */
static int address_mode(bool four)
{
	/* write_reg uses spi_mem_exec_op(), which claims/releases the bus. */
	return flash->write_reg(flash, four ? SPINOR_OP_EN4B : SPINOR_OP_EX4B,
				NULL, 0);
}

static int read_flash(void *ctx, uint32_t off, size_t len, void *buf)
{
	return spi_flash_read(flash, off, len, buf);
}

static int erase_flash(void *ctx, uint32_t off, size_t len)
{
	return spi_flash_erase(flash, off, len);
}

static int write_flash(void *ctx, uint32_t off, size_t len, const void *buf)
{
	return spi_flash_write(flash, off, len, buf);
}

static int nor_read(struct ums *lun, ulong start, lbaint_t count, void *buf)
{
	uint64_t offset = (uint64_t)start * 512, len = (uint64_t)count * 512;
	int ret, end;

	if (start > lun->num_sectors || count > lun->num_sectors - start)
		return -EIO;
	if (!nor_range_valid(lun->start_sector * 512U, lun->num_sectors * 512U,
			     offset, len))
		return -EIO;
	ret = address_mode(true);
	if (!ret)
		ret = read_flash(NULL, lun->start_sector * 512U + offset, len, buf);
	end = address_mode(false);
	return ret || end ? -EIO : count;
}

static int nor_write(struct ums *lun, ulong start, lbaint_t count, const void *buf)
{
	uint64_t len = (uint64_t)count * 512;
	int ret, end;

	if (start > lun->num_sectors || count > lun->num_sectors - start)
		return -EIO;
	if (len > SIZE_MAX)
		return -EIO;
	ret = address_mode(true);
	if (!ret)
		ret = nor_region_write(&io, lun->start_sector * 512U,
				       lun->num_sectors * 512U,
				       (uint64_t)start * 512, len, buf);
	end = address_mode(false);
	return ret || end ? -EIO : count;
}

static struct ums luns[] = {
	{
		.read_sector = nor_read, .write_sector = nor_write,
		.start_sector = NOR_BOOT_OFF / 512,
		.num_sectors = NOR_BOOT_SIZE / 512, .name = "BOOT",
		.block_dev = { .blksz = 512, .log2blksz = 9 },
	}, {
		.read_sector = nor_read, .write_sector = nor_write,
		.start_sector = NOR_USER_OFF / 512,
		.num_sectors = NOR_USER_SIZE / 512, .name = "USERDATA",
		.block_dev = { .blksz = 512, .log2blksz = 9 },
	},
};

static int usb_window(void)
{
	struct udevice *udc;
	int ret;

	/* sunxi-musb uses the legacy MUSB gadget API in this U-Boot version.
	 * Probe its DM device explicitly: the legacy udc_device_get_by_index()
	 * only calls a weak board_usb_init() and does not initialize MUSB. */
	ret = uclass_get_device(UCLASS_USB_GADGET_GENERIC, 0, &udc);
	if (ret)
		return ret;
	ret = fsg_init(luns, ARRAY_SIZE(luns), udc);
	if (ret)
		goto out;
	fsg_set_boot_mode(5000);
	ret = g_dnl_register("usb_dnl_ums");
	if (ret)
		goto reset;
	puts("USB: waiting 5 seconds for a PC; eject BOTH BOOT and USERDATA to boot.\n"
	     "Serial Ctrl+C also continues boot. Keep USB power connected.\n");
	do {
		dm_usb_gadget_handle_interrupts(udc);
		ret = fsg_main_thread(NULL);
		schedule();
	} while (!ret);
	g_dnl_unregister();
reset:
	fsg_set_boot_mode(0);
out:
	device_remove(udc, DM_REMOVE_NORMAL);
	return ret;
}

static int load_kernel(void)
{
	struct udevice *map;
	struct blkmap *bm;
	struct blk_desc *desc;
	char devpart[24];
	loff_t size;
	int ret, end;

	ret = address_mode(true);
	if (!ret)
		ret = read_flash(NULL, NOR_BOOT_OFF, NOR_BOOT_SIZE, (void *)0x41000000);
	end = address_mode(false);
	if (ret || end)
		return CMD_RET_FAILURE;
	ret = blkmap_create_ramdisk("nor-boot", 0x41000000, NOR_BOOT_SIZE, &map);
	if (ret)
		return CMD_RET_FAILURE;
	bm = dev_get_plat(map);
	desc = dev_get_uclass_plat(bm->blk);
	snprintf(devpart, sizeof(devpart), "%d:0", desc->devnum);
	ret = fs_set_blk_dev("blkmap", devpart, FS_TYPE_FAT);
	if (!ret)
		ret = fs_size("uImage", &size);
	if (!ret && (size <= 0 || size > NOR_BOOT_SIZE))
		ret = -EFBIG;
	if (!ret)
		ret = fs_set_blk_dev("blkmap", devpart, FS_TYPE_FAT);
	if (!ret)
		ret = fs_read("uImage", 0x42000000, 0, size, &size);
	blkmap_destroy(map);
	if (ret) {
		puts("NOR BOOT: cannot read uImage; fix BOOT through USB and retry norboot.\n");
		return CMD_RET_FAILURE;
	}
	env_set("bootargs", "console=ttyS0,115200 root=/dev/mtdblock3 "
		"rootfstype=squashfs rootwait");
	return run_command("bootm 0x42000000", 0);
}

static int do_norboot(struct cmd_tbl *cmdtp, int flag, int argc, char *const argv[])
{
	struct udevice *dev;
	int ret;

	if (argc > 1 && strcmp(argv[1], "ums"))
		return CMD_RET_USAGE;
	ret = spi_flash_probe_bus_cs(0, 0, &dev);
	if (ret)
		return CMD_RET_FAILURE;
	flash = dev_get_uclass_priv(dev);
	/* Deliberately limited to the board's 32 MiB Macronix part. */
	if (flash->mtd.size != NOR_SIZE || strcmp(flash->name, "mx25l25635e") ||
	    flash->addr_width != 4) {
		puts("norboot requires MX25L25635E, 32 MiB, four-byte addressing.\n");
		return CMD_RET_FAILURE;
	}
	if (address_mode(false))
		return CMD_RET_FAILURE;
	if (argc == 1)
		return load_kernel();
	io.read = read_flash;
	io.erase = erase_flash;
	io.write = write_flash;
	io.scratch = memalign(ARCH_DMA_MINALIGN, NOR_ERASE);
	io.verify = memalign(ARCH_DMA_MINALIGN, NOR_ERASE);
	if (!io.scratch || !io.verify) {
		free(io.scratch);
		free(io.verify);
		return CMD_RET_FAILURE;
	}
	ret = usb_window();
	free(io.scratch);
	free(io.verify);
	/* Only normal completion, serial exit, or no host may start Linux. */
	if (ret != -ETIMEDOUT && ret != -EPIPE) {
		printf("USB failed (%d); staying in U-Boot.\n", ret);
		return CMD_RET_FAILURE;
	}
	return load_kernel();
}

U_BOOT_CMD(norboot, 2, 0, do_norboot,
	"Boot OpenWrt from NOR",
	"[ums] - optionally expose both FAT volumes until ejected, then boot");
