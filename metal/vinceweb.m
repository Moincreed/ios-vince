// vinceweb.dylib: Safari on the iPad system of the Redmi 5 Plus. The kernel inserts it:
//   vinceenv2=MobileSafari:DYLD_INSERT_LIBRARIES=/usr/lib/vinceweb.dylib
// 1. Video: the phone decodes video in software. 1080p gives 8 pictures a second (2.5 CPUs), so pages are told that
//    this device plays H.264 up to 480p, and YouTube's player is asked for 480p.
//    While a video plays, the shadows and blurs of the page go (filter: drop-shadow, blur).
//    Pages also lose backdrop-filter (the blur of what is behind a button): over a video, iPadOS does it again for every
//    picture, which took the GPU longer than the video itself.
// 2. With VINCEWEB_PROBE (a build flag) each page logs what it waits for to the console: late timers, animation frames,
//    requests without an answer. Only the host and 60 characters of a path are logged.
#import <Foundation/Foundation.h>
#import <WebKit/WebKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <objc/runtime.h>
#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>

static void
vw_log(const char *s)
{
	int fd = open("/dev/console", O_WRONLY | O_NOCTTY | O_CLOEXEC);

	if (fd >= 0) {
		dprintf(fd, "vinceweb: %s\n", s);
		close(fd);
	}
}

static NSString *const vw_video = @
    "(function(){var MAXPX=854*480;"
    "function no(t){t=String(t).toLowerCase();if(!/video/.test(t))return false;"
    "if(/vp0?9|vp8|av01|hvc1|hev1|dvh/.test(t))return true;"
    "var w=/width=(\\d+)/.exec(t),h=/height=(\\d+)/.exec(t);if(w&&h&&w[1]*h[1]>MAXPX*1.05)return true;"
    "var a=/avc[13]\\.[0-9a-f]{4}([0-9a-f]{2})/.exec(t);return !!(a&&parseInt(a[1],16)>31);}"
    "var M=window.MediaSource;if(M&&M.isTypeSupported){var o=M.isTypeSupported;"
    "M.isTypeSupported=function(t){return no(t)?false:o.call(M,t)}}"
    "var C=navigator.mediaCapabilities;if(C&&C.decodingInfo){var d=C.decodingInfo.bind(C);C.decodingInfo=function(c){"
    "var v=c&&c.video;if(v&&(no(v.contentType)||v.width*v.height>MAXPX*1.05))"
    "return Promise.resolve({supported:false,smooth:false,powerEfficient:false,configuration:c});return d(c)}}"
    "if(/(^|\\.)youtube\\.com$/.test(location.hostname))setInterval(function(){"
    "['movie_player','shorts-player'].forEach(function(i){var p=document.getElementById(i);"
    "if(p&&p.setPlaybackQualityRange&&p.getPlaybackQuality)try{var q=p.getPlaybackQuality();"
    "if(/^hd|highres/.test(q))p.setPlaybackQualityRange('tiny','large')}catch(e){}})},1000);"
    // shadows and blurs over a video: each is four more drawings of its area for every picture of the video
    "function scan(){var l=document.getElementsByTagName('*'),s='';for(var i=0;i<l.length;i++){var e=l[i],c=getComputedStyle(e),f=c.filter;"
    "if(f&&f!='none'&&/drop-shadow|blur/.test(f)){s+=' filter '+tag(e)+' '+f.slice(0,60);e.style.setProperty('filter','none','important')}"
    "else if(window.vw_report){var k=(c.webkitMaskImage&&c.webkitMaskImage!='none'?' mask':'')+(c.mixBlendMode!='normal'?' blend':'')"
    "+(f&&f!='none'?' '+f.slice(0,30):'')+(c.opacity<1&&c.opacity>0?' opacity '+c.opacity:'')+(/transform|opacity/.test(c.willChange)?' will':'')"
    "+(c.clipPath&&c.clipPath!='none'?' clip':'')+(c.overflow!='visible'&&c.borderRadius!='0px'?' round':'');"
    "if(k&&c.display!='none'&&e.offsetWidth*e.offsetHeight>40000)s+=' |'+tag(e)+k}}if(s&&window.vw_report)for(var j=0;j<s.length&&j<2400;j+=400)vw_report('scan'+s.slice(j,j+400))}"
    "function tag(e){return e.tagName.toLowerCase()+'.'+String(e.className&&e.className.baseVal||e.className||e.id).slice(0,40)+' '+e.offsetWidth+'x'+e.offsetHeight}"
    "document.addEventListener('playing',function(e){if(e.target.tagName=='VIDEO')[300,2000,6000].forEach(function(t){setTimeout(scan,t)})},true);"
    "})();";

#ifdef VINCEWEB_PROBE
static NSString *const vw_probe = @
    "(function(){var t0=performance.now(),n=0,raf=0,idle=0,late=0,last=t0,open={},id=0;"
    "function r(m){try{window.webkit.messageHandlers.vinceweb.postMessage(String(m))}catch(e){}}window.vw_report=r;"
    "function u(x){try{var a=new URL(x&&x.url||x,location.href);return a.host+a.pathname.slice(0,60)}catch(e){return '?'}}"
    "var F=window.fetch;window.fetch=function(a){var i=++id;open[i]=['fetch '+u(a),performance.now()];"
    "var p=F.apply(this,arguments);p.then(function(){delete open[i]},function(){delete open[i]});return p};"
    "var O=XMLHttpRequest.prototype.open;XMLHttpRequest.prototype.open=function(m,x){var i=++id;open[i]=['xhr '+u(x),performance.now()];"
    "this.addEventListener('loadend',function(){delete open[i]});return O.apply(this,arguments)};"
    "new MutationObserver(function(l){l.forEach(function(m){m.addedNodes.forEach(function(e){"
    "if(e.tagName=='SCRIPT'&&e.src){var i=++id;open[i]=['script '+u(e.src),performance.now()];"
    "e.addEventListener('load',function(){delete open[i]});e.addEventListener('error',function(){delete open[i]})}})})})"
    ".observe(document,{childList:true,subtree:true});"
    "function f(){raf++;requestAnimationFrame(f)}requestAnimationFrame(f);"
    "r('start '+u(location.href)+' '+document.visibilityState);"
    "document.addEventListener('DOMContentLoaded',function(){r('DOMContentLoaded '+Math.round(performance.now()))});"
    "window.addEventListener('load',function(){r('load '+Math.round(performance.now()))});"
    "var s=setInterval(function(){var now=performance.now();late=now-last-1000;last=now;"
    "var w=Object.keys(open).map(function(k){return [now-open[k][1],open[k][0]]}).sort(function(a,b){return b[0]-a[0]});"
    "var P={};try{performance.getEntriesByType('paint').forEach(function(e){P[e.name]=Math.round(e.startTime)})}catch(e){}"
    "var E=performance.getEntriesByType('resource'),L=E.length?E.reduce(function(a,b){return a.responseEnd>b.responseEnd?a:b}):null;"
    "var v=document.querySelector('video');"
    "r(Math.round(now/1000)+'s '+document.readyState+' raf '+raf+' late '+Math.round(late)+' nodes '+document.getElementsByTagName('*').length"
    "+' res '+E.length+(L?' last '+Math.round(L.responseEnd)+' '+u(L.name):'')+' paint '+(P['first-contentful-paint']||'-')"
    "+(v?' video '+v.videoWidth+'x'+v.videoHeight+' rs'+v.readyState+(v.paused?' paused':' at '+v.currentTime.toFixed(1)+' q'+(function(q){return q.totalVideoFrames+'/'+q.droppedVideoFrames})(v.getVideoPlaybackQuality())):'')"
    "+' waiting '+w.length+': '+w.slice(0,4).map(function(x){return Math.round(x[0]/100)/10+'s '+x[1]}).join(', '));"
    "raf=0;if(++n>150)clearInterval(s)},1000);"
    "})();";
#endif

@interface VWHandler : NSObject <WKScriptMessageHandler>
@end

@implementation VWHandler
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message
{
	NSString *s = [message.body description];

	if (s.length > 480) {
		s = [s substringToIndex:480];
	}
	vw_log(s.UTF8String);
}
@end

/* a style sheet of the user: its !important rules win over the page's */
static NSString *const vw_css = @"*,*::before,*::after{-webkit-backdrop-filter:none!important;backdrop-filter:none!important}";

@interface NSObject (VWStyle)
- (id)initWithSource:(NSString *)source forMainFrameOnly:(BOOL)main;
- (void)_addUserStyleSheet:(id)sheet;
@end

static id (*vw_orig_init)(id, SEL, CGRect, id);

static id
vw_init(id self, SEL sel, CGRect frame, id config)
{
	static NSHashTable *seen;
	WKUserContentController *u = [config isKindOfClass:[WKWebViewConfiguration class]] ?
	    [(WKWebViewConfiguration *)config userContentController] : nil;

	if (seen == nil) {
		seen = [NSHashTable weakObjectsHashTable];
	}
	if (u != nil && ![seen containsObject:u]) {
		[seen addObject:u];
		@try {
#ifdef VINCEWEB_PROBE
			[u addScriptMessageHandler:[VWHandler new] name:@"vinceweb"];
			[u addUserScript:[[WKUserScript alloc] initWithSource:vw_probe
			    injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
#endif
			Class sheet = objc_getClass("_WKUserStyleSheet");

			if (sheet != Nil && [u respondsToSelector:@selector(_addUserStyleSheet:)] &&
			    [sheet instancesRespondToSelector:@selector(initWithSource:forMainFrameOnly:)]) {
				[(id)u _addUserStyleSheet:[[sheet alloc] initWithSource:vw_css forMainFrameOnly:NO]];
			} else {
				vw_log("no user style sheets");
			}
			[u addUserScript:[[WKUserScript alloc] initWithSource:vw_video
			    injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:NO]];
		} @catch (NSException *e) {
			vw_log("could not add the page scripts");
		}
	}
	return vw_orig_init(self, sel, frame, config);
}

__attribute__((constructor)) static void
vw_start(void)
{
	Class c = objc_getClass("WKWebView");
	Method m = c ? class_getInstanceMethod(c, sel_registerName("initWithFrame:configuration:")) : NULL;

	if (m == NULL) {
		vw_log("WKWebView not found");
		return;
	}
	vw_orig_init = (id (*)(id, SEL, CGRect, id))method_setImplementation(m, (IMP)vw_init);
	vw_log("loaded");
}
