#include <csp/csp.h>

#include <time.h>
#include <stdlib.h>

#ifdef __linux__
#include <sys/sysinfo.h>
#include <linux/reboot.h>
#include <unistd.h>
#endif

/* -----------------------------------------------------------
 * Host / macOS compatible system layer
 * ----------------------------------------------------------- */

int csp_sys_tasklist(char * out) {
	(void)out;
	return CSP_ERR_NONE;
}

int csp_sys_memfree(void) {

#ifdef __linux__
	struct sysinfo info;
	if (sysinfo(&info) == 0) {
		return info.freeram;
	}
#endif

	/* macOS / host simulation */
	return 0;
}

int csp_sys_uptime(void) {

#ifdef __linux__
	struct sysinfo info;
	if (sysinfo(&info) == 0) {
		return info.uptime;
	}
#endif

	/* fallback */
	return (int)time(NULL);
}

void csp_sys_reboot(void) {

#ifdef __linux__
	reboot(LINUX_REBOOT_CMD_RESTART);
#else
	/* Host simulation: just exit */
	exit(0);
#endif
}

void csp_sys_shutdown(void) {

#ifdef __linux__
	reboot(LINUX_REBOOT_CMD_HALT);
#else
	exit(0);
#endif
}
