// vincekb.dylib: keyboard probe for the iPad port. On a phone-shaped screen (768x1536 points) iPadOS draws its
// keyboard but leaves it almost all below the bottom edge. This prints what UIKit thinks: screen sizes, keyboard
// sizes, the input placement and the keyboard windows with their views, each time the keyboard shows or moves.
// The kernel inserts it into one program, for example:
//   vinceenv2=SpringBoard:DYLD_INSERT_LIBRARIES=/usr/lib/vincekb.dylib
// Built by .github/workflows/vincekb.yml. Messages go to the console as "vincekb: ...".
#import <UIKit/UIKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>

static void
kb_log(NSString *s)
{
	int fd = open("/dev/console", O_WRONLY | O_NOCTTY | O_CLOEXEC);

	if (fd >= 0) {
		dprintf(fd, "vincekb: %s\n", s.UTF8String);
		close(fd);
	}
}

static int kb_lines;

static void
kb_view(UIView *v, int depth, int maxdepth)
{
	if (depth > maxdepth || kb_lines > 400) {
		return;
	}
	kb_lines++;
	kb_log([NSString stringWithFormat:@"%*s%@ %@%@ a=%.2f", depth * 2, "", NSStringFromClass(v.class),
	    NSStringFromCGRect(v.frame), v.hidden ? @" HIDDEN" : @"", v.alpha]);
	NSUInteger n = 0;
	for (UIView *s in v.subviews) {
		if (++n > 10) {
			kb_log([NSString stringWithFormat:@"%*s(%lu more)", depth * 2 + 2, "", (unsigned long)v.subviews.count - 10]);
			break;
		}
		kb_view(s, depth + 1, maxdepth);
	}
}

static NSString *
kb_get(id obj, NSString *key)
{
	@try {
		return [[obj valueForKey:key] description];
	} @catch (NSException *e) {
		return @"?";
	}
}

static void
kb_dump(NSString *why)
{
	kb_lines = 0;
	kb_log([NSString stringWithFormat:@"---- %@", why]);
	UIScreen *sc = UIScreen.mainScreen;
	kb_log([NSString stringWithFormat:@"screen bounds %@ native %@ scale %.2f", NSStringFromCGRect(sc.bounds),
	    NSStringFromCGRect(sc.nativeBounds), sc.scale]);
	if ([sc respondsToSelector:NSSelectorFromString(@"_referenceBounds")]) {
		CGRect r = ((CGRect (*)(id, SEL))objc_msgSend)(sc, NSSelectorFromString(@"_referenceBounds"));
		kb_log([NSString stringWithFormat:@"screen reference bounds %@", NSStringFromCGRect(r)]);
	}
	Class traits = NSClassFromString(@"UIKBScreenTraits");
	if (traits) {
		id t = ((id (*)(id, SEL, id, long))objc_msgSend)(traits, NSSelectorFromString(@"traitsWithScreen:orientation:"), sc, 1);
		kb_log([NSString stringWithFormat:@"traits %@", [t description]]);
	}
	Class impl = NSClassFromString(@"UIKeyboardImpl");
	if (impl) {
		SEL s1 = NSSelectorFromString(@"sizeForInterfaceOrientation:");
		SEL s2 = NSSelectorFromString(@"defaultSizeForInterfaceOrientation:");
		SEL s3 = NSSelectorFromString(@"keyboardSizeForInterfaceOrientation:");
		if ([impl respondsToSelector:s1]) {
			CGSize z = ((CGSize (*)(id, SEL, long))objc_msgSend)(impl, s1, 1);
			kb_log([NSString stringWithFormat:@"UIKeyboardImpl sizeForInterfaceOrientation %@", NSStringFromCGSize(z)]);
		}
		if ([impl respondsToSelector:s2]) {
			CGSize z = ((CGSize (*)(id, SEL, long))objc_msgSend)(impl, s2, 1);
			kb_log([NSString stringWithFormat:@"UIKeyboardImpl defaultSizeForInterfaceOrientation %@", NSStringFromCGSize(z)]);
		}
		if ([impl respondsToSelector:s3]) {
			CGSize z = ((CGSize (*)(id, SEL, long))objc_msgSend)(impl, s3, 1);
			kb_log([NSString stringWithFormat:@"UIKeyboardImpl keyboardSizeForInterfaceOrientation %@", NSStringFromCGSize(z)]);
		}
		id ki = ((id (*)(id, SEL))objc_msgSend)(impl, NSSelectorFromString(@"activeInstance"));
		if (ki) {
			kb_log([NSString stringWithFormat:@"UIKeyboardImpl %@ minimized %@ window %@", NSStringFromCGRect(((UIView *)ki).frame),
			    kb_get(ki, @"isMinimized"), NSStringFromClass([((UIView *)ki).window class])]);
		}
	}
	Class sd = NSClassFromString(@"UIKeyboardSceneDelegate");
	if (sd) {
		id d = ((id (*)(id, SEL))objc_msgSend)(sd, NSSelectorFromString(@"activeKeyboardSceneDelegate"));
		if (d) {
			kb_log([NSString stringWithFormat:@"scene delegate %@ placement %@", NSStringFromClass([d class]), kb_get(d, @"placement")]);
			kb_log([NSString stringWithFormat:@"  inputViewSet %@", kb_get(d, @"inputViewSet")]);
			kb_log([NSString stringWithFormat:@"  visibleFrame %@ keyboardHeight? %@", kb_get(d, @"visibleFrame"),
			    kb_get(d, @"_inputViewsHeight")]);
		}
	}
	SEL all = NSSelectorFromString(@"allWindowsIncludingInternalWindows:onlyVisibleWindows:");
	NSArray *ws = [UIWindow respondsToSelector:all] ?
	    ((id (*)(id, SEL, BOOL, BOOL))objc_msgSend)(UIWindow.class, all, YES, NO) : @[];
	for (UIWindow *w in ws) {
		NSString *c = NSStringFromClass(w.class);
		kb_log([NSString stringWithFormat:@"window %@ frame %@ bounds %@ level %.0f hidden %d transform %@", c,
		    NSStringFromCGRect(w.frame), NSStringFromCGRect(w.bounds), w.windowLevel, w.hidden,
		    NSStringFromCGAffineTransform(w.transform)]);
		if ([c containsString:@"Keyboard"] || [c containsString:@"TextEffects"]) {
			kb_view(w, 1, 9);
		}
	}
}

static void (*kb_orig_place)(id, SEL, id);

static void
kb_place(id self, SEL sel, id p)
{
	kb_log([NSString stringWithFormat:@"%@ setPlacement: %@ %@", NSStringFromClass([self class]), NSStringFromClass([p class]), p]);
	kb_orig_place(self, sel, p);
}

__attribute__((constructor)) static void
kb_init(void)
{
	Class c = NSClassFromString(@"UIInputWindowController");
	Method m = c ? class_getInstanceMethod(c, NSSelectorFromString(@"setPlacement:")) : NULL;
	if (m) {
		kb_orig_place = (void (*)(id, SEL, id))method_setImplementation(m, (IMP)kb_place);
	}
	NSNotificationCenter *nc = NSNotificationCenter.defaultCenter;
	for (NSString *name in @[ UIKeyboardDidShowNotification, UIKeyboardDidChangeFrameNotification ]) {
		[nc addObserverForName:name object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *n) {
			kb_log([NSString stringWithFormat:@"%@ %@", n.name, n.userInfo]);
			kb_dump(n.name);
		}];
	}
	kb_log([NSString stringWithFormat:@"loaded in %@ (placement hook %d)", NSProcessInfo.processInfo.processName, m != NULL]);
}
