/*
 * vince-gputest: run commands on the Adreno 506 from iOS userland through VinceGPU, the way Mesa freedreno will
 * (open the user client, GEM_NEW, map, GEM_INFO iova, GEM_SUBMIT an indirect buffer, WAIT_FENCE), and check the
 * results from the CPU.
 *
 *   1  INFO (0x70): ABI 1, chip id 0x05000600
 *   2  GEM_NEW a 64 KiB command buffer and a 256 KiB target buffer, map both, GEM_INFO their GPU addresses
 *   3  submit CP_MEM_WRITEs to the first word and to one word in each later page of the target (a scattered,
 *      not physically contiguous buffer gets the later ones written somewhere else and they read back 0)
 *   4  WAIT_FENCE, read back
 *   5  1000 submits in a row, timed
 *
 * Output goes to stdout and the console (it is run from launchd with StandardOutPath, or by hand); the last line is
 * "VINCE GPUTEST: PASS" or "VINCE GPUTEST: FAIL <step>".
 */
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <mach/mach.h>

/* IOKit is not in the public iPhoneOS SDK headers; the framework is there, so declare what is used. */
typedef mach_port_t io_object_t;
typedef io_object_t io_service_t;
typedef io_object_t io_connect_t;
typedef const struct __CFDictionary *CFDictionaryRef;
typedef struct __CFDictionary *CFMutableDictionaryRef;
CFMutableDictionaryRef IOServiceMatching(const char *name);
io_service_t IOServiceGetMatchingService(mach_port_t master, CFDictionaryRef matching);
kern_return_t IOServiceOpen(io_service_t service, task_port_t owning, uint32_t type, io_connect_t *connect);
kern_return_t IOServiceClose(io_connect_t connect);
kern_return_t IOObjectRelease(io_object_t object);
kern_return_t IOConnectCallMethod(mach_port_t connection, uint32_t selector, const uint64_t *input, uint32_t inputCnt,
    const void *inputStruct, size_t inputStructCnt, uint64_t *output, uint32_t *outputCnt, void *outputStruct,
    size_t *outputStructCnt);
kern_return_t IOConnectMapMemory64(io_connect_t connect, uint32_t memoryType, task_port_t intoTask,
    mach_vm_address_t *atAddress, mach_vm_size_t *ofSize, uint32_t options);
#define kIOMapAnywhere 0x00000001

struct msm_gem_new { uint64_t size; uint32_t flags, handle; };
struct msm_gem_info { uint32_t handle, info; uint64_t value; uint32_t len, pad; };
struct msm_gem_submit_cmd { uint32_t type, submit_idx, submit_offset, size, pad, nr_relocs; uint64_t relocs; };
struct msm_gem_submit_bo { uint32_t flags, handle; uint64_t presumed; };
struct msm_gem_submit {
	uint32_t flags, fence, nr_bos, nr_cmds;
	uint64_t bos, cmds;
	int32_t fence_fd;
	uint32_t queueid;
	uint64_t in_syncobjs, out_syncobjs;
	uint32_t nr_in_syncobjs, nr_out_syncobjs, syncobj_stride, pad;
};
struct msm_timespec { int64_t seconds, nanoseconds; };
struct msm_wait_fence { uint32_t fence, flags; struct msm_timespec timeout; uint32_t queueid; };
struct gpu_info { uint32_t abi, chip_id, gmem_size, gmem_base; uint64_t va_base, va_size; };

#define SEL_GEM_NEW     0x42
#define SEL_GEM_INFO    0x43
#define SEL_SUBMIT      0x46
#define SEL_WAIT_FENCE  0x47
#define SEL_INFO        0x70
#define SEL_GEM_CLOSE   0x72
#define CP_MEM_WRITE    61

static io_connect_t conn;

static uint32_t
parity(uint32_t v)
{
	uint32_t x = v ^ (v >> 4) ^ (v >> 8) ^ (v >> 12) ^ (v >> 16) ^ (v >> 20) ^ (v >> 24) ^ (v >> 28);
	return (0x9669u >> (x & 0xfu)) & 1u;
}

static uint32_t
pkt7(uint32_t op, uint32_t cnt)
{
	return 0x70000000u | cnt | (parity(cnt) << 15) | ((op & 0x7fu) << 16) | (parity(op) << 23);
}

static kern_return_t
call(uint32_t sel, void *s, size_t len)
{
	size_t out = len;
	return IOConnectCallMethod(conn, sel, NULL, 0, s, len, NULL, NULL, s, &out);
}

static int
gem(uint64_t size, uint32_t *handle, volatile uint32_t **cpu, uint64_t *iova)
{
	struct msm_gem_new n = { size, 0, 0 };
	struct msm_gem_info i = { 0, 1 /* IOVA */, 0, 0, 0 };
	mach_vm_address_t addr = 0;
	mach_vm_size_t len = 0;
	kern_return_t kr;

	if ((kr = call(SEL_GEM_NEW, &n, sizeof(n))) != KERN_SUCCESS) {
		printf("GEM_NEW %llu: 0x%x\n", (unsigned long long)size, kr);
		return -1;
	}
	i.handle = n.handle;
	if ((kr = call(SEL_GEM_INFO, &i, sizeof(i))) != KERN_SUCCESS) {
		printf("GEM_INFO %u: 0x%x\n", n.handle, kr);
		return -1;
	}
	if ((kr = IOConnectMapMemory64(conn, n.handle, mach_task_self(), &addr, &len, kIOMapAnywhere)) != KERN_SUCCESS) {
		printf("map %u: 0x%x\n", n.handle, kr);
		return -1;
	}
	*handle = n.handle;
	*cpu = (volatile uint32_t *)(uintptr_t)addr;
	*iova = i.value;
	printf("buffer %u: %llu bytes, GPU 0x%llx, CPU %p (%llu mapped)\n", n.handle, (unsigned long long)size,
	    (unsigned long long)i.value, (void *)(uintptr_t)addr, (unsigned long long)len);
	return 0;
}

static int
submit_wait(uint32_t cmd_handle, uint32_t tgt_handle, uint32_t words, uint32_t *fence_out)
{
	struct msm_gem_submit_bo bos[2] = { { 0, cmd_handle, 0 }, { 0, tgt_handle, 0 } };
	struct msm_gem_submit_cmd cmd = { 1 /* SUBMIT_CMD_BUF */, 0, 0, words * 4, 0, 0, 0 };
	struct msm_gem_submit s;
	struct msm_wait_fence w;
	struct timespec now;
	kern_return_t kr;

	memset(&s, 0, sizeof(s));
	s.flags = 1; /* MSM_PIPE_3D0 */
	s.nr_bos = 2;
	s.nr_cmds = 1;
	s.bos = (uint64_t)(uintptr_t)bos;
	s.cmds = (uint64_t)(uintptr_t)&cmd;
	s.fence_fd = -1;
	if ((kr = call(SEL_SUBMIT, &s, sizeof(s))) != KERN_SUCCESS) {
		printf("SUBMIT: 0x%x\n", kr);
		return -1;
	}
	clock_gettime(CLOCK_MONOTONIC_RAW, &now);
	memset(&w, 0, sizeof(w));
	w.fence = s.fence;
	w.timeout.seconds = now.tv_sec + 2;
	w.timeout.nanoseconds = now.tv_nsec;
	if ((kr = call(SEL_WAIT_FENCE, &w, sizeof(w))) != KERN_SUCCESS) {
		printf("WAIT_FENCE %u: 0x%x\n", s.fence, kr);
		return -1;
	}
	*fence_out = s.fence;
	return 0;
}

static int
fail(const char *step)
{
	printf("VINCE GPUTEST: FAIL %s\n", step);
	fflush(stdout);
	return 1;
}

int
main(void)
{
	io_service_t svc;
	struct gpu_info info;
	size_t out = sizeof(info);
	uint32_t ch, th, fence = 0, n = 0, page, bad = 0, pages = (256 * 1024) / 16384;
	volatile uint32_t *cmd, *tgt;
	uint64_t civa, tiva;
	kern_return_t kr;
	struct timespec t0, t1;

	(void)civa;
	setvbuf(stdout, NULL, _IOLBF, 0);
	printf("VINCE GPUTEST: start\n");
	svc = IOServiceGetMatchingService(MACH_PORT_NULL /* default main port */, IOServiceMatching("VinceGPU"));
	if (!svc) {
		return fail("no VinceGPU service");
	}
	if ((kr = IOServiceOpen(svc, mach_task_self(), 0, &conn)) != KERN_SUCCESS) {
		printf("IOServiceOpen: 0x%x\n", kr);
		return fail("open");
	}
	IOObjectRelease(svc);

	/* 1 */
	memset(&info, 0, sizeof(info));
	kr = IOConnectCallMethod(conn, SEL_INFO, NULL, 0, NULL, 0, NULL, NULL, &info, &out);
	printf("INFO: 0x%x abi %u chip 0x%08x gmem %u at 0x%x va 0x%llx+0x%llx\n", kr, info.abi, info.chip_id,
	    info.gmem_size, info.gmem_base, (unsigned long long)info.va_base, (unsigned long long)info.va_size);
	if (kr != KERN_SUCCESS || info.abi != 1) {
		return fail("1 info");
	}

	/* 2 */
	if (gem(64 * 1024, &ch, &cmd, &civa) || gem(256 * 1024, &th, &tgt, &tiva)) {
		return fail("2 buffers");
	}
	for (uint32_t i = 0; i < (256 * 1024) / 4; i++) {
		tgt[i] = 0;
	}

	/* 3: page size of the GPU mapping is 4 KiB; check every 4 KiB page */
	pages = (256 * 1024) / 4096;
	for (page = 0; page < pages; page++) {
		uint64_t a = tiva + page * 4096 + 16;
		cmd[n++] = pkt7(CP_MEM_WRITE, 3);
		cmd[n++] = (uint32_t)a;
		cmd[n++] = (uint32_t)(a >> 32);
		cmd[n++] = 0xc0de0000u | page;
	}
	__sync_synchronize();

	/* 4 */
	if (submit_wait(ch, th, n, &fence)) {
		return fail("4 submit");
	}
	for (page = 0; page < pages; page++) {
		uint32_t v = tgt[(page * 4096 + 16) / 4];
		if (v != (0xc0de0000u | page)) {
			if (bad++ < 8) {
				printf("page %u: read 0x%08x, wanted 0x%08x\n", page, v, 0xc0de0000u | page);
			}
		}
	}
	printf("fence %u: %u of %u pages written by the GPU\n", fence, pages - bad, pages);
	if (bad) {
		return fail("4 readback");
	}

	/* 5 */
	cmd[0] = pkt7(CP_MEM_WRITE, 3);
	cmd[1] = (uint32_t)tiva;
	cmd[2] = (uint32_t)(tiva >> 32);
	clock_gettime(CLOCK_MONOTONIC_RAW, &t0);
	for (uint32_t i = 0; i < 1000; i++) {
		cmd[3] = i;
		__sync_synchronize();
		if (submit_wait(ch, th, 4, &fence) || tgt[0] != i) {
			printf("submit %u: tgt 0x%x\n", i, tgt[0]);
			return fail("5 loop");
		}
	}
	clock_gettime(CLOCK_MONOTONIC_RAW, &t1);
	printf("1000 submits in %.1f ms\n", (t1.tv_sec - t0.tv_sec) * 1e3 + (t1.tv_nsec - t0.tv_nsec) / 1e6);

	IOConnectCallMethod(conn, SEL_GEM_CLOSE, (uint64_t[]){ th }, 1, NULL, 0, NULL, NULL, NULL, NULL);
	IOConnectCallMethod(conn, SEL_GEM_CLOSE, (uint64_t[]){ ch }, 1, NULL, 0, NULL, NULL, NULL, NULL);
	IOServiceClose(conn);
	printf("VINCE GPUTEST: PASS\n");
	return 0;
}
