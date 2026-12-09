// vincesafari.dylib: Safari's settings library. iOS 16 keeps Media Source Extensions (the API sites such as YouTube
// need for their 480p to 1080p streams) for iPads; without it YouTube in Safari plays its single 360p file. This turns
// it on for every web view of Safari. The kernel inserts the library into Safari:
//   vinceenv2=MobileSafari:DYLD_INSERT_LIBRARIES=/usr/lib/vincesafari.dylib
// Built by metal/gl.sh. Messages go to the console as "vincesafari: ...". Each page also reports whether it sees
// MediaSource, whether it builds a stream with it, and the size of the video that plays.
#import <Foundation/Foundation.h>
#import <WebKit/WebKit.h>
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

static NSString *const vs_script =
    @"(function(){var last='';"
    "function r(m){m=String(m);if(m==last)return;last=m;"
    "try{window.webkit.messageHandlers.vincesafari.postMessage(m)}catch(e){}}"
    "var M=window.MediaSource;"
    "r(location.host+': MediaSource '+(typeof M)+(M&&M.isTypeSupported?"
    "(', avc1 '+M.isTypeSupported('video/mp4; codecs=\\\"avc1.64001f\\\"')+', vp9 '+"
    "M.isTypeSupported('video/webm; codecs=\\\"vp9\\\"')):'')+', ManagedMediaSource '+(typeof window.ManagedMediaSource));"
    "var c=URL.createObjectURL;URL.createObjectURL=function(o){var u=c.apply(this,arguments);"
    "try{if(o&&/MediaSource/.test(o.constructor.name))r(location.host+': page streams through '+o.constructor.name)}catch(e){}return u};"
    "setInterval(function(){var v=document.querySelector('video');"
    "if(v&&v.videoWidth&&!v.paused)r(location.host+': video '+v.videoWidth+'x'+v.videoHeight+' from '+String(v.currentSrc).slice(0,40))},5000);"
    "})();";

@interface VSHandler : NSObject <WKScriptMessageHandler>
@end

@implementation VSHandler
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message
{
	NSString *s = [message.body description];

	if (s.length > 300) {
		s = [s substringToIndex:300];
	}
	vs_log(s.UTF8String);
}
@end

static void
vs_watch(WKWebViewConfiguration *config)
{
	WKUserContentController *u = config.userContentController;
	static NSHashTable *seen;

	if (u == nil) {
		return;
	}
	if (seen == nil) {
		seen = [NSHashTable weakObjectsHashTable];
	}
	if ([seen containsObject:u]) {
		return;
	}
	[seen addObject:u];
	@try {
		[u addScriptMessageHandler:[VSHandler new] name:@"vincesafari"];
		[u addUserScript:[[WKUserScript alloc] initWithSource:vs_script injectionTime:WKUserScriptInjectionTimeAtDocumentStart
		    forMainFrameOnly:YES]];
	} @catch (NSException *e) {
		vs_log("could not add the page report");
	}
}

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
	if ([config isKindOfClass:[WKWebViewConfiguration class]]) {
		vs_watch(config);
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
