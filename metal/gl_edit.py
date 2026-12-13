"""Changes to iOSPlus10's NegroniGL and its Mesa tree for the Redmi 5 Plus (metal/gl.sh runs this in the iOSPlus10 tree)."""
import glob


def sub(path, old, new, count=1):
    t = open(path).read()
    assert t.count(old) == count, (path, t.count(old), old)
    open(path, 'w').write(t.replace(old, new))


N = 'userland/negronigl/'
# IOSurface rows are multiples of 64 bytes. Freedreno asks for 256 because of GMEM, which is off here (FD_MESA_DEBUG=sysmem).
sub(glob.glob('out/gpu/mesa-*/src/gallium/drivers/freedreno/freedreno_resource.c')[0],
    '''   if (rsc->layout.pitch0 < (prsc->width0 * rsc->layout.cpp) ||
       fd_resource_pitch(rsc, 0) != rsc->layout.pitch0)
      goto fail;
''', '''   if (is_a5xx(screen) && handle->stride % 64 == 0)
      rsc->layout.pitchalign = 6;

   if (rsc->layout.pitch0 < (prsc->width0 * rsc->layout.cpp) ||
       fd_resource_pitch(rsc, 0) != rsc->layout.pitch0)
      goto fail;
''')
# A surface the GPU cannot use (not in one physical piece) is copied by the CPU when it is only sampled.
sub(N + 'surface.c', '''"negronigl: %s: IOSurface %u describe failed: %d", why, info.surface, errno);
			return false;
''', '''"negronigl: %s: IOSurface %u describe failed: %d", why, info.surface, errno);
			return strncmp(why, "attach", 6) != 0 && plane_copy(s, target, format, type, plane, why);
''')
sub(N + 'surface.c', '''		    why, IOSurfaceGetID(s), (unsigned)w, (unsigned)h, (unsigned)pitch, pixel_format);
		return false;
''', '''		    why, IOSurfaceGetID(s), (unsigned)w, (unsigned)h, (unsigned)pitch, pixel_format);
		return strncmp(why, "attach", 6) != 0 && plane_copy(s, target, format, type, plane, why);
''')
# the test runs as a launchd job: its output goes to the kernel console
sub(N + 'tools/ngl_test.c', 'setenv("NEGRONIGL_LOG", "stderr", 0);', 'setenv("NEGRONIGL_LOG", "console", 0);')
# The log: backboardd closes file descriptors it did not open, so the console is opened again when a write fails.
sub(N + 'log.c', '''		(void)write(log_fd, line, (size_t)n);
''', '''		if (write(log_fd, line, (size_t)n) < 0) {
			log_open();
			if (log_fd >= 0) (void)write(log_fd, line, (size_t)n);
		}
''')
sub(N + 'log.c', '''		log_fd = open("/dev/console", O_WRONLY | O_CLOEXEC | O_NOCTTY);
''', '''		int fd = open("/dev/console", O_WRONLY | O_CLOEXEC | O_NOCTTY);
		log_fd = fd >= 0 ? fcntl(fd, F_DUPFD_CLOEXEC, 200) : -1;
		if (log_fd < 0) log_fd = fd;
		else close(fd);
''')
# The kernel waits for the GPU where that is needed (the display, the lock of a surface; xnu/patches 0245): no glFinish.
sub(N + 'view.c', 'if (!ngl_drm_kernel_waits_for_gpu()) {', 'if (0) {')
sub(N + 'eagl.c', '''	return ngl_bind_surface(s, NGL_TGT((GLenum)target), (GLenum)format, (GLenum)type, plane, "texImageIOSurface");
}

/* the public''', '''	BOOL ok = ngl_bind_surface(s, NGL_TGT((GLenum)target), (GLenum)format, (GLenum)type, plane, "texImageIOSurface");
	static unsigned binds, failed;
	if ((ok && binds < 40 && ++binds) || (!ok && failed < 40 && ++failed)) {
		ngl_log("negronigl: texImageIOSurface %u fmt %#x %ux%u %#lx/%#lx/%#lx: %s", IOSurfaceGetID(s), IOSurfaceGetPixelFormat(s),
		    w, h, (unsigned long)ifmt, (unsigned long)format, (unsigned long)type, ok ? "ok" : "FAILED");
	}
	return ok;
}

/* the public''')
# A picture without a pixel format (CoreAnimation's own, 4 bytes a pixel) that the GPU cannot read in place is copied too.
sub(N + 'surface.c', 'return strncmp(why, "attach", 6) != 0 && plane_copy(',
    'return (strncmp(why, "attach", 6) != 0 || IOSurfaceGetPixelFormat(s) == 0) && plane_copy(', 2)
sub(N + 'surface.c', '''	if (format == 0) {              /* CA did not say''', '''	bool argb = format == 0 && planes == 0 && bpe == 4 && IOSurfaceGetPixelFormat(s) == 0;
	if (argb) {
		format = GL_RGBA;
		type = GL_UNSIGNED_BYTE;
	} else if (format == 0) {       /* CA did not say''')
sub(N + 'surface.c', 'ngl_copy_forget(st, tex); ngl_set_swizzle(st, target, false); }', 'ngl_copy_forget(st, tex); ngl_set_swizzle(st, target, argb); }')
# CoreAnimation's OpenGL renderer has no shader for its functions 0x2d (vibrantColorMatrix: the lock screen's clock) and
# 0x14 (a colour matrix on premultiplied colours), and drops what is drawn with them. Its table of shader expressions gets
# one for each, and the shader rewriter adds what they call. Idea and formulas: ios-sailfish tools/sweetgl/eagl.c.
sub(N + 'eagl.c', '''void
ngl_eagl_install(void)
{
''', r'''#include <mach/mach.h>
extern const void *_dyld_get_shared_cache_range(size_t *length);

static bool
write_const(void *at, const void *val, size_t len, vm_prot_t back)
{
	vm_address_t page = (vm_address_t)at & ~(vm_address_t)vm_page_mask;
	if (vm_protect(mach_task_self(), page, vm_page_size, FALSE, VM_PROT_READ | VM_PROT_WRITE | VM_PROT_COPY) != KERN_SUCCESS) {
		return false;
	}
	memcpy(at, val, len);
	vm_protect(mach_task_self(), page, vm_page_size, FALSE, back);
	return true;
}

static void
install_texfns(void)
{
	static const struct { uint8_t fn; const char *expr; } fns[] = {{0x2d, "ngl_vcm(color * s0)"}, {0x14, "ngl_cm4(s0)"}};
	/* QuartzCore in the arm64 shared caches of 20H392: tex_fragment_shaders, and create_shader's table of uniforms */
	static const struct { uint8_t uuid[16]; size_t table, cases; } caches[] = {
		{{0x8f, 0x97, 0x04, 0x52, 0xc9, 0xe3, 0x3e, 0x88, 0xb1, 0x14, 0xfe, 0xb1, 0x86, 0x4b, 0xc9, 0xe0},
		    0x55b48a10, 0x855e1e4 - 0x11},      /* iPhone X */
		{{0x9b, 0xec, 0x38, 0x0a, 0x3e, 0x28, 0x39, 0xa3, 0x83, 0xf7, 0xd8, 0xc8, 0x38, 0xa3, 0x56, 0xf9},
		    0x557f8a10, 0x84de1e4 - 0x11},      /* iPad (5th generation) */
	};
	const size_t uuid_offset = 0x58;
	const size_t table_entries = 0x2e;
	size_t len = 0, table_offset = 0, cases_offset = 0;
	const char *cache = _dyld_get_shared_cache_range(&len);
	for (size_t i = 0; cache != NULL && len >= uuid_offset + 16 && i < sizeof(caches) / sizeof(caches[0]); i++) {
		if (memcmp(cache + uuid_offset, caches[i].uuid, 16) == 0) {
			table_offset = caches[i].table;
			cases_offset = caches[i].cases;
		}
	}
	if (table_offset == 0) {
		ngl_log("negronigl: unfamiliar shared cache, skipping QuartzCore colour tables");
		return;
	}
	if (len < table_offset + table_entries * sizeof(const char *) || len < cases_offset + table_entries) {
		ngl_log("negronigl: shared cache does not contain the complete QuartzCore colour tables");
		return;
	}
	const char **table = (const char **)(cache + table_offset);
	uint8_t *cases = (uint8_t *)(cache + cases_offset);
	if (memcmp(cases + 0x11, "\0\0\0\xde\0\0\0\xde\xde\x0f\x0f\xde", 12) != 0 || table[0x13] == NULL ||
	    strcmp(table[0x13], "colorMatrix4x4Bias(s0)") != 0) {
		ngl_log("negronigl: not the QuartzCore known: no vibrant colours");
		return;
	}
	for (size_t i = 0; i < sizeof(fns) / sizeof(fns[0]); i++) {
		uint8_t zero = 0;
		bool ok = table[fns[i].fn] == NULL && cases[fns[i].fn] == 0xde &&
		    write_const(&cases[fns[i].fn], &zero, 1, VM_PROT_READ | VM_PROT_EXECUTE) &&
		    write_const(&table[fns[i].fn], &fns[i].expr, sizeof(char *), VM_PROT_READ);
		ngl_log("negronigl: function %#x = %s: %s", fns[i].fn, fns[i].expr, ok ? "installed" : "FAILED");
	}
}

void
ngl_eagl_install(void)
{
	install_texfns();
''')
sub(N + 'shaders.c', '''char *
ngl_shader_rewrite(struct ngl_state *st, GLuint shader, char *src)
{
	uint8_t kind = 0;
''', r'''static const char vcm_func[] =
    "lowp vec4 ngl_vcm(lowp vec4 s) {\n"
    "  lowp vec4 d = gl_LastFragData[0];\n"
    "  lowp vec4 u = vec4(d.rgb / max(d.a, .005), d.a);\n"
    "  u = u.r * color_matrix[0] + u.g * color_matrix[1] + u.b * color_matrix[2] + u.a * color_matrix[3] + color_matrix[4];\n"
    "  u.a = clamp(u.a, 0., 1.);\n"
    "  u.rgb = clamp(u.rgb * u.a, 0., 1.);\n"
    "  return mix(d, u, s.a);\n"
    "}\n";
static const char cm4_func[] =
    "lowp vec4 ngl_cm4(lowp vec4 s) {\n"
    "  return clamp(s.r * color_matrix[0] + s.g * color_matrix[1] + s.b * color_matrix[2] + s.a * color_matrix[3]\n"
    "    + color_matrix[4], 0., 1.);\n"
    "}\n";

static char *
add_functions(char *src)
{
	bool vcm = strstr(src, "ngl_vcm(") != NULL, cm4 = strstr(src, "ngl_cm4(") != NULL;
	if (!vcm && !cm4) {
		return src;
	}
	for (size_t i = 0, l = strlen(src); i < l; i += 400) {
		ngl_log("negronigl:  | %.400s", src + i);
	}
	if (strstr(src, "vec4 color;") == NULL) {
		src = replace_all(src, "ngl_vcm(color * s0)", "ngl_vcm(s0)");
	}
	bool matrix = strstr(src, "color_matrix[5];") != NULL;
	const char *at = strstr(src, "void main");
	if (at == NULL) {
		return src;
	}
	size_t pos = (size_t)(at - src);
	if (vcm) {
		src = insert_at(src, pos, vcm_func);
	}
	if (cm4) {
		src = insert_at(src, pos, cm4_func);
	}
	if (!matrix) {
		src = insert_at(src, pos, "uniform lowp vec4 color_matrix[5];\n");
	}
	if (vcm && strstr(src, "GL_EXT_shader_framebuffer_fetch") == NULL && ngl_fbfetch_native()) {
		src = insert_at(src, after_version(src), "#extension GL_EXT_shader_framebuffer_fetch : require\n");
	}
	return src;
}

char *
ngl_shader_rewrite(struct ngl_state *st, GLuint shader, char *src)
{
	uint8_t kind = 0;
	src = add_functions(src);
''')
# A copy of a surface is made again when the surface has changed: CoreAnimation binds a surface's texture once, as on iOS it
# is the surface's own memory. Without this a video showed the same few pictures over and over.
sub(N + 'negronigl.h', '''	GLenum format, type;
};
''', '''	GLenum format, type;
	uint32_t plane;
};
''')
sub(N + 'surface.c', '''	size_t planes = IOSurfaceGetPlaneCount(s);
	if (!on ||''', '''	size_t planes = IOSurfaceGetPlaneCount(s);
	GLenum format0 = format, type0 = type;
	uint32_t seed = IOSurfaceGetSeed(s);
	if (!on ||''')
sub(N + 'surface.c', '''	if (err == GL_NO_ERROR) ngl_tex_size(target, 0, (GLsizei)w, (GLsizei)h);
''', '''	if (err == GL_NO_ERROR) ngl_tex_size(target, 0, (GLsizei)w, (GLsizei)h);
	if (err == GL_NO_ERROR && st && tex != 0 && tex < NGL_NAMES && strncmp(why, "attach", 6) != 0) {
		st->copies[tex] = (struct ngl_copy){.surface = (IOSurfaceRef)CFRetain(s), .seed = seed, .format = format0,
		    .type = type0, .plane = plane};
	}
''')
sub(N + 'surface.c', '''	(void)st; (void)unit; (void)active;
''', '''	GLuint tex = st != NULL ? st->unit_held[unit] : 0;
	if (tex == 0 || tex >= NGL_NAMES) return;
	struct ngl_copy c = st->copies[tex];
	if (c.surface == NULL || IOSurfaceGetSeed(c.surface) == c.seed) return;
	if (*active < 0) *active = ngl_active_unit();
	glActiveTexture(GL_TEXTURE0 + unit);
	CFRetain(c.surface);
	plane_copy(c.surface, GL_TEXTURE_2D, c.format, c.type, c.plane, "texImageIOSurface");
	CFRelease(c.surface);
''')
# Mesa gives jobs to the kernel from a thread of its own: a flush waits until that has been done, or the display shows a
# picture that the kernel does not know yet is being drawn (the screen flickered).
F = glob.glob('out/gpu/mesa-*/src/freedreno/drm/freedreno_ringbuffer_sp.c')[0]
sub(F, '''static void
fd_submit_sp_flush_execute(void *job, void *gdata, int thread_index)
{
''', '''static unsigned ngl_jobs_given, ngl_jobs_done;
void ngl_jobs_wait(void);

void
ngl_jobs_wait(void)
{
   pthread_mutex_lock(&flush_mtx);
   unsigned last = ngl_jobs_given;
   while ((int)(ngl_jobs_done - last) < 0)
      pthread_cond_wait(&flush_cnd, &flush_mtx);
   pthread_mutex_unlock(&flush_mtx);
}

static void
fd_submit_sp_flush_execute(void *job, void *gdata, int thread_index)
{
''')
sub(F, '''   pipe->last_submit_fence = fd_submit->base.fence;
   pthread_cond_broadcast(&flush_cnd);
''', '''   pipe->last_submit_fence = fd_submit->base.fence;
   ngl_jobs_done++;
   pthread_cond_broadcast(&flush_cnd);
''')
sub(F, '''   if (fd_device_threaded_submit(submit->pipe->dev)) {
      util_queue_add_job(''', '''   pthread_mutex_lock(&flush_mtx);
   ngl_jobs_given++;
   pthread_mutex_unlock(&flush_mtx);
   if (fd_device_threaded_submit(submit->pipe->dev)) {
      util_queue_add_job(''')
sub(N + 'view.c', '''		glFlush();
''', '''		extern void ngl_jobs_wait(void);
		glFlush();
		ngl_jobs_wait();
''')
# Draws in the order they were made. Mesa's reordering crashed backboardd (a job used after it was gone), above all with videos.
sub(N + 'negronigl.c', 'setenv("FD_MESA_DEBUG", "sysmem", 0);', 'setenv("FD_MESA_DEBUG", "sysmem,inorder", 0);')
# NEGRONIGL_PROF (a file: /private/var/db/negronigl/prof, or the build's default below): every 5 seconds the time spent in
# the driver's calls, texture barriers, changes of the target and copies of surfaces; and all draws of one video picture.
sub(N + 'log.c', '''static pthread_once_t once = PTHREAD_ONCE_INIT;
''', r'''#include <stdatomic.h>
#include <time.h>
static _Atomic uint64_t prof_ns[24], prof_n[24], prof_bytes[24];
static _Atomic uint64_t prof_at;
static char prof_lines[220][150];
bool ngl_prof_tracing;  /* this picture's draws are timed: the GPU is waited for before and after each */
static _Atomic unsigned prof_line;
static _Atomic bool prof_video;
static unsigned prof_traces;
static uint64_t prof_frame;

uint64_t
ngl_prof_now(void)
{
	return clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
}

/* what: 0-15 driver calls by number, 16 barriers, 17 targets changed, 18 copies of surfaces, 19 draws, 20 pictures */
void
ngl_prof_add(unsigned what, uint64_t ns, uint64_t bytes)
{
	if (what < 24) {
		prof_ns[what] += ns;
		prof_n[what]++;
		prof_bytes[what] += bytes;
	}
	if (what == 18) {
		prof_video = true;
	}
}

void
ngl_prof_draw(const char *fmt, ...)
{
	unsigned i = prof_line++;
	if (i < 220) {
		va_list ap;
		va_start(ap, fmt);
		vsnprintf(prof_lines[i], sizeof(prof_lines[i]), fmt, ap);
		va_end(ap);
	}
}

/* a picture is done */
void
ngl_prof_frame(void)
{
	uint64_t now = ngl_prof_now(), at = prof_at;
	unsigned lines = prof_line;
	prof_n[20]++;
	bool traced = ngl_prof_tracing;
	ngl_prof_tracing = prof_video && prof_traces < 3 && prof_n[20] % 32 == 31;
	if (traced) {
		prof_traces++;
		ngl_log("negronigl: PROF picture of %u draws, %llu us since the last one", lines,
		    (unsigned long long)(now - prof_frame) / 1000);
		for (unsigned i = 0; i < lines && i < 220; i++) {
			ngl_log("negronigl: PROF  %s", prof_lines[i]);
		}
	}
	prof_frame = now;
	prof_line = 0;
	prof_video = false;
	if (at == 0) {
		prof_at = now;
	} else if (now - at > 5000000000ull) {
		char s[460];
		int n = 0;
		prof_at = now;
		s[0] = 0;
		for (unsigned i = 0; i < 24 && n < (int)sizeof(s) - 50; i++) {
			uint64_t c = atomic_exchange(&prof_n[i], 0), t = atomic_exchange(&prof_ns[i], 0), b = atomic_exchange(&prof_bytes[i], 0);
			if (c != 0) {
				n += snprintf(s + n, sizeof(s) - (size_t)n, " %u:%llu/%llums", i, (unsigned long long)c, (unsigned long long)t / 1000000);
				if (b != 0) n += snprintf(s + n, sizeof(s) - (size_t)n, "/%lluK", (unsigned long long)b / 1024);
			}
		}
		ngl_log("negronigl: PROF %llu ms:%s", (unsigned long long)(now - at) / 1000000, s);
	}
}

static pthread_once_t once = PTHREAD_ONCE_INIT;
''')
PROF = '''uint64_t ngl_prof_now(void);
void ngl_prof_add(unsigned what, uint64_t ns, uint64_t bytes);
void ngl_prof_draw(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
void ngl_prof_frame(void);
extern bool ngl_prof_tracing;
'''
sub(N + 'drm/negroni_drm.h', '''void ngl_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
''', '''void ngl_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
''' + PROF)
sub(N + 'drm/negroni_drm.c', '''	(void)fd;
	int e = command(index, data, size);
''', '''	(void)fd;
	uint64_t t = ngl_prof_now();
	int e = command(index, data, size);
	ngl_prof_add((unsigned)index, ngl_prof_now() - t, 0);
''')
sub(N + 'surface.c', '''	glTexImage2D(target, 0, (GLint)ifmt, (GLsizei)w, (GLsizei)h, 0, format, type, base);
	GLenum err = glGetError();
''', '''	uint64_t prof_t = ngl_prof_now();
	glTexImage2D(target, 0, (GLint)ifmt, (GLsizei)w, (GLsizei)h, 0, format, type, base);
	GLenum err = glGetError();
	ngl_prof_add(18, ngl_prof_now() - prof_t, row * h);
''')
sub(N + 'view.c', '''	if (finish_mode) {
		glFinish();
''', '''	ngl_prof_frame();
	if (finish_mode) {
		glFinish();
''')
sub(N + 'eagl.c', '''static void
draw_prep(struct ngl_state *st)
{
''', '''static void
draw_trace(GLint prog, GLint fbt, int barrier)
{
	static GLint last = -1;
	GLint v[4] = {0}, s[4] = {0}, fb = 0;
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	glGetIntegerv(GL_VIEWPORT, v);
	if (glIsEnabled(GL_SCISSOR_TEST)) glGetIntegerv(GL_SCISSOR_BOX, s);
	ngl_prof_add(19, 0, 0);
	if (fb != last) ngl_prof_add(17, 0, 0);
	if (barrier) ngl_prof_add(16, 0, 0);
	if (ngl_prof_tracing) ngl_prof_draw("%llu fb %d%s tex %d prog %d view %dx%d scissor %d,%d %dx%d blend %d%s",
	    (unsigned long long)(ngl_prof_now() / 1000 % 10000000), fb, fb != last ? " NEW" : "", fbt, prog, v[2], v[3],
	    s[0], s[1], s[2], s[3], glIsEnabled(GL_BLEND), barrier == 2 ? " FETCH" : barrier ? " SELF" : "");
	last = fb;
}

static void
draw_prep(struct ngl_state *st)
{
''')
sub(N + 'eagl.c', '''	if (fbt <= 0) {
		return;
	}
	bool barrier = false;
''', '''	if (fbt <= 0) {
		draw_trace(prog, fbt, 0);
		return;
	}
	bool barrier = false;
''')
sub(N + 'eagl.c', '''	if (barrier) {
		glTextureBarrierNV();
	}
''', '''	draw_trace(prog, fbt, barrier ? prog < NGL_NAMES && st->fbf_sampler[prog] > 0 ? 2 : 1 : 0);
	if (barrier) {
		glTextureBarrierNV();
	}
''')
# A texture barrier ended the job and started another one. Draws go straight to memory here (sysmem), so it is enough that
# the GPU writes back its colour cache and drops its texture cache between two draws (what the end of a job and the start
# of the next one do). The file /private/var/db/negronigl/barrier_job brings the old way back.
G5 = glob.glob('out/gpu/mesa-*/src/gallium/drivers/freedreno/a5xx/fd5_gmem.c')[0]
sub(G5, '''void
fd5_gmem_init(struct pipe_context *pctx) disable_thread_safety_analysis
{
''', '''static void
fd5_texture_barrier(struct pipe_context *pctx, unsigned flags) disable_thread_safety_analysis
{
   static int job = -1;
   struct fd_context *ctx = fd_context(pctx);

   if (job < 0)
      job = access("/private/var/db/negronigl/barrier_job", F_OK) == 0;
   if (job || !FD_DBG(SYSMEM)) {
      pctx->flush(pctx, NULL, 0);
      return;
   }

   struct fd_batch *batch = fd_context_batch(ctx);
   struct fd_ringbuffer *ring = batch->draw;

   fd5_event_write(batch, ring, PC_CCU_FLUSH_COLOR_TS, true);
   fd_reset_wfi(batch);
   fd_wfi(batch, ring);
   fd5_cache_flush(batch, ring);
   fd5_event_write(batch, ring, PC_CCU_INVALIDATE_COLOR, false);
   fd_reset_wfi(batch);
   fd_wfi(batch, ring);
   fd_batch_reference(&batch, NULL);
}

void
fd5_gmem_init(struct pipe_context *pctx) disable_thread_safety_analysis
{
   pctx->texture_barrier = fd5_texture_barrier;
''')
sub(G5, '#include "pipe/p_state.h"\n', '#include <unistd.h>\n#include "pipe/p_state.h"\n')
sub(glob.glob('out/gpu/mesa-*/src/gallium/drivers/freedreno/freedreno_context.c')[0],
    '   pctx->texture_barrier = fd_texture_barrier;\n',
    '   if (!pctx->texture_barrier)\n      pctx->texture_barrier = fd_texture_barrier;\n')
# the GPU's time of each draw of a traced picture
for f, call in (('DrawArrays', 'glDrawArrays(mode, first, count);'), ('DrawElements', 'glDrawElements(mode, count, type, indices);')):
    sub(N + 'eagl.c', '	draw_prep(st_of(rctx));\n	' + call + '\n', '''	draw_prep(st_of(rctx));
	if (__builtin_expect(ngl_prof_tracing, 0)) {
		glFinish();
		uint64_t t = ngl_prof_now();
		''' + call + '''
		glFinish();
		ngl_prof_draw("  ^ %llu us, %d points", (unsigned long long)(ngl_prof_now() - t) / 1000, count);
	} else {
		''' + call + '''
	}
''')
# Hidden drawing: CoreAnimation draws every layer from the back to the front, also those that an opaque layer covers later
# (under a video: 5 solid rectangles, the page and 6 more layers, 50 ms of 100). When an opaque rectangle is drawn, earlier
# draws of the same job that lie inside it become NOPs before the GPU sees them. The file /private/var/db/negronigl/no_drop
# turns it off.
sub(glob.glob('out/gpu/mesa-*/src/gallium/drivers/freedreno/a5xx/fd5_draw.h')[0], '''   OUT_PKT7(ring, CP_DRAW_INDX_OFFSET, idx_buffer ? 7 : 3);
''', '''   OUT_PKT7(ring, CP_DRAW_INDX_OFFSET, idx_buffer ? 7 : 3);
   if (ring == batch->draw) {
      /* negronigl: where the draw is, so that it can be taken back */
      ngl_draw_count++;
      ngl_draw.at = ring->cur - 1;
      ngl_draw.words = idx_buffer ? 7 : 3;
      ngl_draw.batch = batch->seqno;
   }
''')
sub(glob.glob('out/gpu/mesa-*/src/gallium/drivers/freedreno/a5xx/fd5_draw.h')[0], '''static inline void
fd5_draw(struct fd_batch *batch,''', '''struct ngl_draw {
   uint32_t *at;
   uint32_t words, batch;
};
extern struct ngl_draw ngl_draw, ngl_hide[64];
extern unsigned ngl_draw_count, ngl_hide_count;

static inline void
fd5_draw(struct fd_batch *batch,''')
sub(G5, '''   static int job = -1;
   struct fd_context *ctx = fd_context(pctx);
''', '''   static int job = -1;
   struct fd_context *ctx = fd_context(pctx);

   if (ngl_hide_count) {
      for (unsigned i = 0; i < ngl_hide_count; i++) {
         if (ctx->batch && !ctx->batch->flushed && ctx->batch->seqno == ngl_hide[i].batch)
            *ngl_hide[i].at = pm4_pkt7_hdr(CP_NOP, ngl_hide[i].words);
      }
      ngl_hide_count = 0;
      return;
   }
''')
sub(G5, '''static void
fd5_texture_barrier(''', '''struct ngl_draw ngl_draw, ngl_hide[64];
unsigned ngl_draw_count, ngl_hide_count;

static void
fd5_texture_barrier(''')
sub(N + 'negronigl.h', '''	uint16_t prog_units[NGL_NAMES];''', '''	uint8_t pos_known[NGL_NAMES];            /* the two below are known (read once per link) */
	GLint pos_attr[NGL_NAMES], pos_matrix[NGL_NAMES];
	uint16_t prog_units[NGL_NAMES];''')
sub(N + 'eagl.c', '''	draw_trace(prog, fbt, barrier ?''', '''	st->reads_target = barrier;
	draw_trace(prog, fbt, barrier ?''')
sub(N + 'negronigl.h', '''	uint8_t pos_known[NGL_NAMES];''', '''	bool reads_target;                       /* the draw to come reads what it draws on */
	uint8_t pos_known[NGL_NAMES];''')
sub(N + 'eagl.c', '''void
ngl_h_DrawArrays(void *rctx,''', r'''/* a draw's place in the job that is being made (Mesa, a5xx/fd5_draw.h) */
struct ngl_draw { uint32_t *at; uint32_t words, batch; };
extern struct ngl_draw ngl_draw, ngl_hide[64];
extern unsigned ngl_draw_count, ngl_hide_count;
/* what has been drawn on the current target, and the rectangles around it (clip space) */
static struct { struct ngl_draw d; float r[4]; } drawn[64];
static unsigned drawn_n, drawn_count;
static GLint drawn_fb = -1;
static float drawn_r[4];
static bool drawn_known;

/* memory of a buffer object or of the program */
static const uint8_t *
buffer_read(GLenum target, GLuint buffer, const void *at, size_t len, bool *unmap)
{
	GLint mapped = 0;
	void *p = NULL;
	*unmap = false;
	if (buffer == 0) return at;
	glGetBufferParameteriv(target, GL_BUFFER_MAPPED, &mapped);
	if (mapped) {
		glGetBufferPointerv(target, GL_BUFFER_MAP_POINTER, &p);
		return p ? (const uint8_t *)p + (uintptr_t)at : NULL;
	}
	p = glMapBufferRange(target, (GLintptr)at, (GLsizeiptr)len, GL_MAP_READ_BIT);
	*unmap = p != NULL;
	return p;
}

/* The rectangle (clip space) that a draw of at most 6 points fills or lies in. False: not known. */
static bool
draw_rect(struct ngl_state *st, GLint prog, GLint first, GLsizei count, GLenum type, const void *indices, float r[4], bool *full)
{
	unsigned idx[6], lo = ~0u, hi = 0, corners = 0;
	GLint on = 0, size = 0, ty = 0, stride = 0, vbo = 0, ebo = 0, was = 0;
	void *ptr = NULL;
	bool unmap = false;
	float m[16], x[6], y[6];
	*full = false;
	if (prog <= 0 || prog >= NGL_NAMES || count < 3 || count > 6) return false;
	if (!st->pos_known[prog]) {
		st->pos_known[prog] = 1;
		st->pos_attr[prog] = glGetAttribLocation((GLuint)prog, "vertex_position");
		st->pos_matrix[prog] = glGetUniformLocation((GLuint)prog, "vertex_matrix");
	}
	if (st->pos_attr[prog] < 0 || st->pos_matrix[prog] < 0) return false;
	if (type != 0) {
		size_t is = type == GL_UNSIGNED_BYTE ? 1 : type == GL_UNSIGNED_SHORT ? 2 : 4;
		glGetIntegerv(GL_ELEMENT_ARRAY_BUFFER_BINDING, &ebo);
		const uint8_t *p = buffer_read(GL_ELEMENT_ARRAY_BUFFER, (GLuint)ebo, indices, is * (size_t)count, &unmap);
		if (p == NULL) return false;
		for (GLsizei i = 0; i < count; i++) {
			idx[i] = is == 1 ? p[i] : is == 2 ? ((const uint16_t *)(const void *)p)[i] : ((const uint32_t *)(const void *)p)[i];
		}
		if (unmap) glUnmapBuffer(GL_ELEMENT_ARRAY_BUFFER);
	} else {
		for (GLsizei i = 0; i < count; i++) idx[i] = (unsigned)(first + i);
	}
	for (GLsizei i = 0; i < count; i++) {
		lo = idx[i] < lo ? idx[i] : lo;
		hi = idx[i] > hi ? idx[i] : hi;
	}
	GLuint a = (GLuint)st->pos_attr[prog];
	glGetVertexAttribiv(a, GL_VERTEX_ATTRIB_ARRAY_ENABLED, &on);
	glGetVertexAttribiv(a, GL_VERTEX_ATTRIB_ARRAY_SIZE, &size);
	glGetVertexAttribiv(a, GL_VERTEX_ATTRIB_ARRAY_TYPE, &ty);
	glGetVertexAttribiv(a, GL_VERTEX_ATTRIB_ARRAY_STRIDE, &stride);
	glGetVertexAttribiv(a, GL_VERTEX_ATTRIB_ARRAY_BUFFER_BINDING, &vbo);
	glGetVertexAttribPointerv(a, GL_VERTEX_ATTRIB_ARRAY_POINTER, &ptr);
	static unsigned told;
	if (told < 3) {
		told++;
		ngl_log("negronigl: points: on %d size %d type %#x stride %d vbo %d ebo %d index %#x", on, size, ty, stride, vbo, ebo, type);
	}
	if (!on || ty != GL_FLOAT || size < 2 || hi - lo > 64) return false;
	if (stride == 0) stride = size * 4;
	glGetUniformfv((GLuint)prog, st->pos_matrix[prog], m);
	if (vbo != 0) {
		glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &was);
		if (was != vbo) glBindBuffer(GL_ARRAY_BUFFER, (GLuint)vbo);
	}
	const uint8_t *v = buffer_read(GL_ARRAY_BUFFER, (GLuint)vbo, (const uint8_t *)ptr + (size_t)lo * (size_t)stride,
	    (size_t)(hi - lo) * (size_t)stride + (size_t)size * 4, &unmap);
	bool ok = v != NULL;
	for (GLsizei i = 0; i < count && ok; i++) {
		float p[4] = {0, 0, 0, 1};
		memcpy(p, v + (size_t)(idx[i] - lo) * (size_t)stride, (size_t)size * 4);
		float w = m[3] * p[0] + m[7] * p[1] + m[11] * p[2] + m[15] * p[3];
		x[i] = m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12] * p[3];
		y[i] = m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13] * p[3];
		ok = w > 0.9999f && w < 1.0001f;
	}
	if (unmap) glUnmapBuffer(GL_ARRAY_BUFFER);
	if (vbo != 0 && was != vbo) glBindBuffer(GL_ARRAY_BUFFER, (GLuint)was);
	if (!ok) return false;
	r[0] = r[2] = x[0];
	r[1] = r[3] = y[0];
	for (GLsizei i = 1; i < count; i++) {
		r[0] = x[i] < r[0] ? x[i] : r[0];
		r[1] = y[i] < r[1] ? y[i] : r[1];
		r[2] = x[i] > r[2] ? x[i] : r[2];
		r[3] = y[i] > r[3] ? y[i] : r[3];
	}
	const float e = 0.00005f;
	for (GLsizei i = 0; i < count; i++) {
		bool l = x[i] < r[0] + e, g = x[i] > r[2] - e, b = y[i] < r[1] + e, t = y[i] > r[3] - e;
		if ((!l && !g) || (!b && !t)) return true;     /* not a rectangle along the axes: only the bounds */
		corners |= 1u << ((g ? 1 : 0) | (t ? 2 : 0));
	}
	*full = corners == 15 && r[2] - r[0] > 4 * e && r[3] - r[1] > 4 * e;
	return true;
}

/* before a draw: earlier ones that it covers are taken out of the job */
static void
hidden_draws(struct ngl_state *st, GLenum mode, GLint first, GLsizei count, GLenum type, const void *indices)
{
	static int off = -1;
	GLint prog = 0, fb = 0;
	float *r = drawn_r;
	bool full = false;
	unsigned hidden = 0;
	if (off < 0) off = access(NGL_GATE_DIR "/no_drop", F_OK) == 0;
	if (off) return;
	glGetIntegerv(GL_FRAMEBUFFER_BINDING, &fb);
	if (fb != drawn_fb || st->reads_target) {
		drawn_fb = fb;
		drawn_n = 0;
	}
	glGetIntegerv(GL_CURRENT_PROGRAM, &prog);
	drawn_known = draw_rect(st, prog, first, count, type, indices, r, &full);
	drawn_count = ngl_draw_count;
	for (int i = 0; i < 4 && drawn_known; i++) r[i] = r[i] < -1 ? -1 : r[i] > 1 ? 1 : r[i];
	if (full && drawn_n > 0 && !st->reads_target && !glIsEnabled(GL_BLEND) && !glIsEnabled(GL_SCISSOR_TEST) &&
	    !glIsEnabled(GL_STENCIL_TEST) && !glIsEnabled(GL_DEPTH_TEST) &&
	    ((mode == GL_TRIANGLES && count == 6) || ((mode == GL_TRIANGLE_STRIP || mode == GL_TRIANGLE_FAN) && count == 4))) {
		const float e = 0.0001f;
		GLboolean mask[4] = {0};
		unsigned keep = 0;
		glGetBooleanv(GL_COLOR_WRITEMASK, mask);
		for (unsigned i = 0; i < drawn_n && mask[0] && mask[1] && mask[2] && mask[3]; i++) {
			const float *d = drawn[i].r;
			if (r[0] <= d[0] + e && r[1] <= d[1] + e && r[2] >= d[2] - e && r[3] >= d[3] - e) {
				ngl_hide[hidden++] = drawn[i].d;
			} else {
				drawn[keep++] = drawn[i];
			}
		}
		if (hidden != 0) {
			drawn_n = keep;
			ngl_hide_count = hidden;
			glTextureBarrierNV();
			ngl_hide_count = 0;
			ngl_prof_add(21, 0, (uint64_t)hidden * 1024);
		}
	}
	if (ngl_prof_tracing) {
		ngl_prof_draw("  rect %s %d %d %d %d hides %u", full ? "full" : drawn_known ? "bounds" : "?", drawn_known ? (int)(r[0] * 10000) : 0,
		    drawn_known ? (int)(r[1] * 10000) : 0, drawn_known ? (int)(r[2] * 10000) : 0, drawn_known ? (int)(r[3] * 10000) : 0, hidden);
	}
}

/* after a draw */
static void
drawn_add(void)
{
	if (drawn_known && drawn_n < 64 && ngl_draw_count == drawn_count + 1) {
		drawn[drawn_n].d = ngl_draw;
		memcpy(drawn[drawn_n++].r, drawn_r, sizeof(drawn_r));
	}
}

void
ngl_h_DrawArrays(void *rctx,''')
for call in ('mode, first, count, 0, NULL', 'mode, 0, count, type, indices'):
    f = 'DrawArrays' if 'first' in call else 'DrawElements'
    at = '	draw_prep(st_of(rctx));\n	if (__builtin_expect(ngl_prof_tracing, 0)) {\n		glFinish();\n		uint64_t t = ngl_prof_now();\n		gl' + f + '('
    sub(N + 'eagl.c', at, at.replace('(rctx));\n', '(rctx));\n	hidden_draws(st_of(rctx), ' + call + ');\n', 1))
sub(N + 'eagl.c', '	NGL_POST(65);\n', '	drawn_add();\n	NGL_POST(65);\n')
sub(N + 'eagl.c', '	NGL_POST(67);\n', '	drawn_add();\n	NGL_POST(67);\n')
# the trace: only the draws of big targets
t = open(N + 'eagl.c').read()
t = t.replace('	if (ngl_prof_tracing) ngl_prof_draw("%llu fb', '	trace_big = v[2] >= 1000;\n	if (ngl_prof_tracing && trace_big) ngl_prof_draw("%llu fb')
t = t.replace('	if (ngl_prof_tracing) {\n		ngl_prof_draw("  rect', '	if (ngl_prof_tracing && trace_big) {\n		ngl_prof_draw("  rect')
t = t.replace('		ngl_prof_draw("  ^ ', '		if (trace_big) ngl_prof_draw("  ^ ')
t = t.replace('static void\ndraw_trace(', 'static bool trace_big;\nstatic void\ndraw_trace(')
open(N + 'eagl.c', 'w').write(t)
sub(N + 'eagl.c', '''	if (fbt <= 0) {
		draw_trace(prog, fbt, 0);
''', '''	st->reads_target = false;
	if (fbt <= 0) {
		draw_trace(prog, fbt, 0);
''')
sub(N + 'shaders.c', '	st->prog_units[program] = 0;\n', '	st->prog_units[program] = 0;\n	st->pos_known[program] = 0;\n')
sub(N + 'eagl.c', '#include <string.h>\n', '#include <string.h>\n#include <unistd.h>\n')
