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
