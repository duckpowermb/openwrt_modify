/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef UMS_BOOT_POLICY_H
#define UMS_BOOT_POLICY_H
#include <stdbool.h>

struct ums_boot_policy {
	unsigned long timeout, started;
	unsigned int ejected;
	bool configured;
};

static inline bool ums_boot_timed_out(const struct ums_boot_policy *p,
				     unsigned long now)
{
	return p->timeout && !p->configured && now - p->started >= p->timeout;
}

static inline bool ums_boot_eject(struct ums_boot_policy *p, unsigned int lun,
				 unsigned int nluns, unsigned int start_stop)
{
	if (!p->timeout || lun >= nluns || nluns > 8)
		return false;
	if ((start_stop & 3) == 2)
		p->ejected |= 1U << lun;
	return p->ejected == (1U << nluns) - 1;
}
#endif
