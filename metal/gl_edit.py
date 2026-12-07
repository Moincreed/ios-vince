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
sub(N + 'eagl.c', 'ngl_env_on("NEGRONIGL_GLERR", false)', 'ngl_env_on("NEGRONIGL_GLERR", true)')
# The first picture uploads, and any that fail, in the log.
sub(N + 'eagl.c', '''	glTexImage2D(target, level, internalformat, width, height, border, format, type, pixels);
	NGL_POST(301);
''', '''	GLenum before = glGetError();
	glTexImage2D(target, level, internalformat, width, height, border, format, type, pixels);
	GLenum after = glGetError();
	static unsigned uploads, failed;
	if ((pixels != NULL && uploads < 40 && ++uploads) || (after != GL_NO_ERROR && failed < 40 && ++failed)) {
		ngl_log("negronigl: TexImage2D level %d %dx%d %#x/%#x/%#x data %d: error %#x (before %#x)", level, width, height,
		    internalformat, format, type, pixels != NULL, after, before);
	}
''')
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
