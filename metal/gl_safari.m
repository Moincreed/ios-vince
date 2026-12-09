// vincesafari.dylib: Safari's settings library. iOS 16 keeps Media Source Extensions (the API sites such as YouTube
// need for their 480p to 1080p streams) for iPads; without it YouTube in Safari plays its single 360p file. This turns
// it on for every web view of Safari. The kernel inserts the library into Safari:
//   vinceenv2=MobileSafari:DYLD_INSERT_LIBRARIES=/usr/lib/vincesafari.dylib
// Built by metal/gl.sh. Messages go to the console as "vincesafari: ...".
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>

static void
vs_log(const char *s)
{
	int fd = open("/dev/console", O_WRONLY | O_NOCTTY | O_CLOEXEC);

	if (fd >= 0) {
		dprintf(fd, "vincesafari: %s\n", s);
		close(fd);
	}
}

static id (*vs_orig_init)(id, SEL, CGRect, id);
static int vs_done;

static id
vs_init(id self, SEL sel, CGRect frame, id config)
{
	SEL get = sel_registerName("preferences"), set = sel_registerName("_setMediaSourceEnabled:");
	id prefs = config ? ((id (*)(id, SEL))objc_msgSend)(config, get) : nil;

	if (prefs != nil && class_respondsToSelector(object_getClass(prefs), set)) {
		((void (*)(id, SEL, BOOL))objc_msgSend)(prefs, set, YES);
		if (vs_done++ == 0) {
			vs_log("Media Source Extensions on");
		}
	} else if (vs_done == 0) {
		vs_log("no preferences to change");
	}
	return vs_orig_init(self, sel, frame, config);
}

__attribute__((constructor)) static void
vs_start(void)
{
	Class c = objc_getClass("WKWebView");
	Method m = c ? class_getInstanceMethod(c, sel_registerName("initWithFrame:configuration:")) : NULL;

	if (m == NULL) {
		vs_log("WKWebView not found");
		return;
	}
	vs_orig_init = (id (*)(id, SEL, CGRect, id))method_setImplementation(m, (IMP)vs_init);
	vs_log("loaded");
}
