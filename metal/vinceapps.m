// vinceapps.dylib: in SpringBoard, says on the console what iPadOS thinks of an app that does not appear (VINCEAPP_ID,
// for example com.google.ios.youtube) next to one that does. Without VINCEAPP_ID: where each touch in SpringBoard lands. Test builds only.
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void
say(NSString *s)
{
	static int fd = -1;
	if (fd < 0) fd = open("/dev/console", O_WRONLY | O_NOCTTY);
	for (NSUInteger at = 0; at < s.length; at += 380) {
		char line[900];
		int n = snprintf(line, sizeof(line), "vinceapps: %s\n", [s substringWithRange:NSMakeRange(at, MIN((NSUInteger)380, s.length - at))].UTF8String);
		if (n > 0) (void)write(fd >= 0 ? fd : 2, line, (size_t)MIN(n, (int)sizeof(line) - 1));
	}
}

// every getter without arguments of a class that returns a number or an object
static NSString *
facts(id o, Class c, NSArray *only)
{
	NSMutableString *s = [NSMutableString string];
	unsigned n = 0;
	objc_property_t *p = class_copyPropertyList(c, &n);
	for (unsigned i = 0; i < n; i++) {
		char *g = property_copyAttributeValue(p[i], "G"), *t = property_copyAttributeValue(p[i], "T");
		NSString *name = @(property_getName(p[i]));
		SEL sel = sel_registerName(g ? g : name.UTF8String);
		if (only && ![only containsObject:name]) continue;
		if (t == NULL || ![o respondsToSelector:sel]) continue;
		@try {
			if (strchr("Bc", t[0])) [s appendFormat:@" %@=%d", name, ((BOOL (*)(id, SEL))objc_msgSend)(o, sel)];
			else if (strchr("iIsSlLqQC", t[0])) [s appendFormat:@" %@=%lld", name, ((long long (*)(id, SEL))objc_msgSend)(o, sel)];
			else if (only && t[0] == '@') {
				NSString *d = [((id (*)(id, SEL))objc_msgSend)(o, sel) description];
				[s appendFormat:@" %@=%@", name, d.length > 160 ? [d substringToIndex:160] : d];
			}
		} @catch (id e) {
			[s appendFormat:@" %@=!", name];
		}
	}
	return s;
}

static id
get(id o, const char *sel)
{
	SEL s = sel_registerName(sel);
	return [o respondsToSelector:s] ? ((id (*)(id, SEL))objc_msgSend)(o, s) : nil;
}

static id
get1(id o, const char *sel, id a)
{
	SEL s = sel_registerName(sel);
	return [o respondsToSelector:s] ? ((id (*)(id, SEL, id))objc_msgSend)(o, s, a) : nil;
}

static void
look(NSString *b)
{
	id proxy = get1(objc_getClass("LSApplicationProxy"), "applicationProxyForIdentifier:", b);
	say([NSString stringWithFormat:@"== %@ proxy %@", b, proxy]);
	if (proxy) {
		say(facts(proxy, objc_getClass("LSApplicationProxy"), nil));
		say(facts(proxy, objc_getClass("LSApplicationProxy"), @[@"appTags", @"applicationType", @"supportedDeviceFamily", @"installType", @"bundleURL", @"signerIdentity", @"requiredDeviceCapabilities", @"deviceFamily", @"appState", @"applicationVariant"]));
		id state = get(proxy, "appState");
		say([NSString stringWithFormat:@"state %@", facts(state, [state class], nil)]);
	}
	NSError *e = nil;
	Class r = objc_getClass("LSApplicationRecord");
	id rec = [r alloc];
	SEL init = sel_registerName("initWithBundleIdentifier:allowPlaceholder:error:");
	rec = [rec respondsToSelector:init] ? ((id (*)(id, SEL, id, BOOL, NSError **))objc_msgSend)(rec, init, b, YES, &e) : nil;
	say([NSString stringWithFormat:@"record %@ error %@", rec, e]);
	if (rec) say(facts(rec, r, nil));
	id sb = get(objc_getClass("SBApplicationController"), "sharedInstance");
	say([NSString stringWithFormat:@"SBApplicationController: %@", get1(sb, "applicationWithBundleIdentifier:", b)]);
	id fb = get(objc_getClass("FBSApplicationLibrary"), "sharedInstance") ?: get(objc_getClass("FBApplicationLibrary"), "sharedInstance");
	say([NSString stringWithFormat:@"library %@: %@", [fb class], get1(fb, "installedApplicationWithBundleIdentifier:", b)]);
	id model = get(get(objc_getClass("SBIconController"), "sharedInstance"), "model") ?: get(get(objc_getClass("SBIconController"), "sharedInstance"), "iconModel");
	id icon = get1(model, "applicationIconForBundleIdentifier:", b);
	SEL vis = sel_registerName("isIconVisible:");
	say([NSString stringWithFormat:@"icon model %@ icon %@ visible %d", [model class], icon,
	    icon && [model respondsToSelector:vis] ? ((BOOL (*)(id, SEL, id))objc_msgSend)(model, vis, icon) : -1]);
}

// each touch SpringBoard gets: where it lands, and what its window looks like. For alerts that do not react.
static void (*send0)(id, SEL, UIEvent *);

static NSString *
chain(UIView *v)
{
	NSMutableString *s = [NSMutableString string];
	for (UIResponder *r = v; r; r = r.nextResponder) {
		[s appendFormat:@" < %@", NSStringFromClass([r class])];
		if ([r isKindOfClass:[UIView class]]) {
			UIView *w = (UIView *)r;
			if (!w.userInteractionEnabled) [s appendString:@"(no interaction)"];
			if (w.gestureRecognizers.count < 12) for (UIGestureRecognizer *g in w.gestureRecognizers) [s appendFormat:@"[%@ %ld%@]", NSStringFromClass([g class]), (long)g.state, g.enabled ? @"" : @" off"];
		}
	}
	return s;
}

static void
send1(id self, SEL sel, UIEvent *e)
{
	@try {
		if (e.type == UIEventTypeTouches) {
			for (UITouch *t in e.allTouches) {
				if (t.phase != UITouchPhaseBegan && t.phase != UITouchPhaseEnded && t.phase != UITouchPhaseCancelled) continue;
				CGPoint p = [t locationInView:nil];
				say([NSString stringWithFormat:@"touch phase %ld at %.0f,%.0f window %@ level %.0f scene %@ message %@ view %@", (long)t.phase, p.x, p.y,
				    NSStringFromClass([t.window class]), t.window.windowLevel, t.window.windowScene.session.persistentIdentifier,
				    get(t, "_authenticationMessage") ? @"yes" : @"no", t.view ? chain(t.view) : @"none"]);
			}
		}
	} @catch (id x) {
		say(@"touch: exception");
	}
	send0(self, sel, e);
}

static void
windows(void)
{
	for (UIWindow *w in ((NSArray * (*)(id, SEL, BOOL, BOOL))objc_msgSend)([UIWindow class], sel_registerName("allWindowsIncludingInternalWindows:onlyVisibleWindows:"), YES, YES)) {
		UIView *hit = [w hitTest:CGPointMake(316, 826) withEvent:nil];
		say([NSString stringWithFormat:@"window %@ level %.0f %@ interaction %d hit %@", NSStringFromClass([w class]), w.windowLevel, NSStringFromCGRect(w.frame),
		    w.userInteractionEnabled, hit ? NSStringFromClass([hit class]) : @"none"]);
	}
}

// says when a method runs; for methods whose arguments and result are numbers or objects
static void
trace(const char *cls, const char *name)
{
	Class c = objc_getClass(cls);
	SEL sel = sel_registerName(name);
	Method m = class_getInstanceMethod(c, sel);
	if (m == NULL) {
		say([NSString stringWithFormat:@"no method %s %s", cls, name]);
		return;
	}
	long (*was)(id, SEL, long, long, long, long) = (long (*)(id, SEL, long, long, long, long))method_getImplementation(m);
	IMP now = imp_implementationWithBlock(^long (id self, long a, long b, long d, long e) {
		say([NSString stringWithFormat:@"-> %s %s %lx %lx self %@", cls, name, a, b, NSStringFromClass([self class])]);
		long r = was(self, sel, a, b, d, e);
		say([NSString stringWithFormat:@"<- %s %s = %lx", cls, name, r]);
		return r;
	});
	if (!class_addMethod(c, sel, now, method_getTypeEncoding(m))) method_setImplementation(m, now);
}

__attribute__((constructor)) static void
start(void)
{
	if (strcmp(getprogname(), "SpringBoard") != 0) return;
	dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 30ll * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
		Method m = class_getInstanceMethod([[UIApplication sharedApplication] class], @selector(sendEvent:));
		trace("UIInterfaceActionSelectionTrackingController", "_handleActionSelectionGestureRecognizer:");
		trace("UIInterfaceActionSelectionTrackingController", "_isPresentedAndVisible");
		trace("UIInterfaceActionSelectionTrackingController", "_allowSelectionForCurrentGestureLocationWithGestureRecognizer:");
		trace("UIInterfaceActionSelectionTrackingController", "_invokeHandlerForInterfaceAction:");
		trace("UIInterfaceActionRepresentationView", "setHighlighted:");
		trace("UIInterfaceAction", "_invokeHandlerWithCompletionBlock:");
		trace("UIAlertController", "_invokeHandlersForAction:");
		trace("SBUserNotificationAlert", "configure:requirePasscodeForActions:");
		trace("SBUserNotificationAlert", "dismissIfNecessaryWithResponse:customButtonResponse:");
		trace("SBUserNotificationAlert", "_sendResponseAndCleanUp:customButtonResponse:");
		trace("SBUserNotificationAlert", "didDeactivateForReason:");
		trace("SBAlertItemsController", "_deactivateAlertItem:reason:animated:alertDismissCompletion:");
		send0 = (void (*)(id, SEL, UIEvent *))method_setImplementation(m, (IMP)send1);
	});
	static dispatch_source_t ti;
	ti = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
	dispatch_source_set_timer(ti, dispatch_time(DISPATCH_TIME_NOW, 120ll * NSEC_PER_SEC), 20ll * NSEC_PER_SEC, NSEC_PER_SEC);
	dispatch_source_set_event_handler(ti, ^{
		say(@"-- windows");
		windows();
	});
	dispatch_resume(ti);
	if (getenv("VINCEAPP_ID") == NULL) return;
	dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 60ll * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
		NSString *b = @(getenv("VINCEAPP_ID"));
		@try {
			look(@"com.apple.freeform");
			look(b);
		} @catch (id e) {
			say([NSString stringWithFormat:@"exception %@", e]);
		}
		id ws = get(objc_getClass("LSApplicationWorkspace"), "defaultWorkspace");
		say([NSString stringWithFormat:@"open %@: %d", b, ((BOOL (*)(id, SEL, id))objc_msgSend)(ws, sel_registerName("openApplicationWithBundleID:"), b)]);
	});
}
