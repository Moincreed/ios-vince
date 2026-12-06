/*
 * vince-fdtest: Mesa's freedreno gallium driver on the phone's Adreno 506, through VinceGPU. Creates the screen and a
 * context, clears and reads back a render target, draws a scaled textured quad (compiled shaders) and checks each
 * pixel, then times full-screen work. The last line is "VINCE FDTEST: PASS" or "VINCE FDTEST: FAIL <step>".
 */
#include <stdio.h>
#include <string.h>
#include <time.h>
#include "pipe/p_context.h"
#include "pipe/p_screen.h"
#include "pipe/p_state.h"
#include "util/u_inlines.h"
#include "util/box.h"
#include "util/xmlconfig.h"
#include "util/driconf.h"
#include "xf86drm.h"
#include "freedreno_screen.h"

static const driOptionDescription options[] = {
#include "driinfo_freedreno.h"
};

static struct pipe_screen *screen;
static struct pipe_context *ctx;

static int
fail(const char *step)
{
	printf("VINCE FDTEST: FAIL %s\n", step);
	fflush(stdout);
	return 1;
}

static double
now(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC_RAW, &t);
	return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}

static struct pipe_resource *
texture(unsigned w, unsigned h)
{
	struct pipe_resource t;
	memset(&t, 0, sizeof(t));
	t.target = PIPE_TEXTURE_2D;
	t.format = PIPE_FORMAT_R8G8B8A8_UNORM;
	t.width0 = w;
	t.height0 = h;
	t.depth0 = t.array_size = 1;
	t.bind = PIPE_BIND_RENDER_TARGET | PIPE_BIND_SAMPLER_VIEW;
	return screen->resource_create(screen, &t);
}

static void
clear(struct pipe_resource *r, float red, float green, float blue, float alpha)
{
	struct pipe_framebuffer_state fb;
	union pipe_color_union c = { .f = { red, green, blue, alpha } };

	memset(&fb, 0, sizeof(fb));
	fb.width = r->width0;
	fb.height = r->height0;
	fb.layers = 1;
	fb.samples = 1;
	fb.nr_cbufs = 1;
	fb.cbufs[0].texture = r;
	fb.cbufs[0].format = r->format;
	ctx->set_framebuffer_state(ctx, &fb);
	ctx->clear(ctx, PIPE_CLEAR_COLOR0, 0xf, 0xff, NULL, &c, 1.0, 0);
}

static void
blit(struct pipe_resource *dst, struct pipe_resource *src)
{
	struct pipe_blit_info b;
	memset(&b, 0, sizeof(b));
	b.dst.resource = dst;
	b.dst.format = dst->format;
	u_box_2d(0, 0, dst->width0, dst->height0, &b.dst.box);
	b.src.resource = src;
	b.src.format = src->format;
	u_box_2d(0, 0, src->width0, src->height0, &b.src.box);
	b.mask = PIPE_MASK_RGBA;
	b.filter = PIPE_TEX_FILTER_NEAREST;
	ctx->blit(ctx, &b);
}

static void
finish(void)
{
	struct pipe_fence_handle *f = NULL;
	ctx->flush(ctx, &f, 0);
	if (f) {
		screen->fence_finish(screen, ctx, f, 2000000000ull);
		screen->fence_reference(screen, &f, NULL);
	}
}

static uint32_t
want(unsigned x, unsigned y)
{
	return 0xff000000u | (x * 8) | (y * 8) << 8 | ((x ^ y) & 31) << 18;
}

int
main(void)
{
	driOptionCache info, cache;
	struct pipe_screen_config config;
	struct pipe_resource *rt, *small, *big, *screen1, *screen2;
	struct pipe_transfer *xfer;
	struct pipe_box box;
	uint32_t data[32 * 32], *p;
	unsigned bad, x, y;
	double t;
	int fd;

	/* launchd gives its jobs no console: open it, so the result is in the boot log */
	if (freopen("/dev/console", "w", stdout) == NULL) {
		freopen("/private/var/tmp/vince-fdtest.log", "w", stdout);
	}
	freopen("/dev/console", "w", stderr);
	setvbuf(stdout, NULL, _IOLBF, 0);
	printf("VINCE FDTEST: start\n");
	fd = drmOpenWithType("msm", NULL, 0);
	if (fd < 0) {
		printf("open %d\n", fd);
		return fail("open");
	}
	memset(&info, 0, sizeof(info));
	memset(&cache, 0, sizeof(cache));
	memset(&config, 0, sizeof(config));
	driParseOptionInfo(&info, options, sizeof(options) / sizeof(options[0]));
	config.options = &cache;
	config.options_info = &info;
	screen = fd_screen_create(fd, &config, NULL);
	if (!screen) {
		return fail("screen");
	}
	printf("screen: %s\n", screen->get_name(screen));
	ctx = screen->context_create(screen, NULL, 0);
	if (!ctx) {
		return fail("context");
	}

	/* clear */
	rt = texture(64, 64);
	if (!rt) {
		return fail("texture");
	}
	clear(rt, 1.0f, 0.5f, 0.25f, 1.0f);
	u_box_2d(0, 0, 64, 64, &box);
	p = ctx->texture_map(ctx, rt, 0, PIPE_MAP_READ, &box, &xfer);
	if (!p) {
		return fail("map");
	}
	for (bad = 0, y = 0; y < 64; y++) {
		for (x = 0; x < 64; x++) {
			uint32_t v = p[y * xfer->stride / 4 + x];
			if (v != 0xff4080ffu && v != 0xff407fffu && v != 0xff3f80ffu && v != 0xff3f7fffu && bad++ < 4) {
				printf("clear %u,%u: 0x%08x\n", x, y, v);
			}
		}
	}
	ctx->texture_unmap(ctx, xfer);
	if (bad) {
		return fail("clear");
	}
	printf("clear ok\n");

	/* scaled textured draw */
	small = texture(32, 32);
	big = texture(64, 64);
	for (y = 0; y < 32; y++) {
		for (x = 0; x < 32; x++) {
			data[y * 32 + x] = want(x, y);
		}
	}
	u_box_2d(0, 0, 32, 32, &box);
	ctx->texture_subdata(ctx, small, 0, PIPE_MAP_WRITE, &box, data, 32 * 4, 0);
	blit(big, small);
	u_box_2d(0, 0, 64, 64, &box);
	p = ctx->texture_map(ctx, big, 0, PIPE_MAP_READ, &box, &xfer);
	if (!p) {
		return fail("map 2");
	}
	for (bad = 0, y = 0; y < 64; y++) {
		for (x = 0; x < 64; x++) {
			uint32_t v = p[y * xfer->stride / 4 + x];
			if (v != want(x / 2, y / 2) && bad++ < 4) {
				printf("draw %u,%u: 0x%08x, wanted 0x%08x\n", x, y, v, want(x / 2, y / 2));
			}
		}
	}
	ctx->texture_unmap(ctx, xfer);
	if (bad) {
		printf("%u wrong\n", bad);
		return fail("draw");
	}
	printf("textured draw ok\n");

	/* speed, at the size iOS draws */
	screen1 = texture(828, 1792);
	screen2 = texture(1080, 2160);
	t = now();
	for (x = 0; x < 60; x++) {
		clear(screen1, x / 60.0f, 0, 0, 1);
		blit(screen2, screen1);
		finish();
	}
	t = now() - t;
	printf("60 frames of clear + full-screen scaled draw: %.1f ms each\n", t / 60);
	printf("VINCE FDTEST: PASS\n");
	return 0;
}
