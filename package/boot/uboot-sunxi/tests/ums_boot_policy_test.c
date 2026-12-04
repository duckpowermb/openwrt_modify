// SPDX-License-Identifier: GPL-2.0+
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <ums_boot_policy.h>

int main(void)
{
	struct ums_boot_policy p = { .timeout = 5000, .started = 100 };
	assert(!ums_boot_timed_out(&p, 5099));
	assert(ums_boot_timed_out(&p, 5100));
	p.configured = true;
	assert(!ums_boot_timed_out(&p, 999999));
	/* STOP without LoEj and START must never boot. */
	assert(!ums_boot_eject(&p, 0, 2, 0));
	assert(!ums_boot_eject(&p, 0, 2, 1));
	assert(!ums_boot_eject(&p, 0, 2, 3));
	assert(p.ejected == 0);
	assert(!ums_boot_eject(&p, 0, 2, 2));
	assert(!ums_boot_eject(&p, 0, 2, 2));
	assert(ums_boot_eject(&p, 1, 2, 2));
	assert(!ums_boot_eject(&p, 2, 2, 2));
	p.timeout = 0;
	assert(!ums_boot_timed_out(&p, ULONG_MAX));
	assert(!ums_boot_eject(&p, 1, 2, 2));
	/* Timer rollover, as on a long-running 32-bit U-Boot. */
	p.started = ULONG_MAX - 100;
	p.timeout = 5000;
	p.configured = false;
	assert(!ums_boot_timed_out(&p, 50));
	assert(ums_boot_timed_out(&p, 5000));
	puts("USB boot policy: enumeration timeout, all-LUN eject and timer rollover passed");
	return 0;
}
