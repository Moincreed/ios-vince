/*
 * vince-sink: stand-in for daemons that only crash on this port and are not needed to use the phone.
 *
 * duetexpertd (Siri / app suggestions) dies with a trap on every start, and launchd starts it again on each of its ~60
 * launch events: 44 crashes in one boot log, each one loading the proactive frameworks on a 1.4 GHz A53 that also draws
 * the screen in software. The root fix-up points its job at this program (/usr/libexec/vince-duetx, a path of the same
 * length as /usr/libexec/duetexpertd so the launchd cache is patched in place). It checks in every mach service of the
 * job and drops each connection at once, as vince-p2pd does for wifip2pd, so clients get an immediate error instead
 * of waiting, and launchd sees a job that stays up.
 *
 * The same stand-in also runs the jobs of fairplayd.H2 (/usr/libexec/vincefpd2: FairPlay needs keys this phone does not
 * have, it crashed and was restarted 167 times in one boot because its job is KeepAlive) and lskdd
 * (/usr/libexec/vlskd: exited and was started again 1095 times in one boot).
 *
 * And vmd (voicemail: spins without a SIM, 165 s of CPU in 11 minutes; /usr/libexec/vsvmd) and axassetsd (starts speech
 * extensions that crash, over and over; /usr/libexec/vsaxas).
 *
 * Which job it stands in for comes from argv[0].
 */
#include <dispatch/dispatch.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef void *xpc_object_t;
typedef xpc_object_t xpc_connection_t;
typedef void (^xpc_handler_t)(xpc_object_t object);
struct _xpc_type_s;
extern const struct _xpc_type_s _xpc_type_connection;
extern const struct _xpc_type_s *xpc_get_type(xpc_object_t object);
extern xpc_connection_t xpc_connection_create_mach_service(const char *name, dispatch_queue_t targetq, uint64_t flags);
extern void xpc_connection_set_event_handler(xpc_connection_t connection, xpc_handler_t handler);
extern void xpc_connection_resume(xpc_connection_t connection);
extern void xpc_connection_cancel(xpc_connection_t connection);

#define LISTENER 1u

static const char *const duet_services[] = {
	"com.apple.ModeEntityScorer",
	"com.apple.duet.appPrediction.inspection",
	"com.apple.duet.appPreference.prediction",
	"com.apple.duet.expertcenter",
	"com.apple.notifications.logging",
	"com.apple.private.alloy.apppredictionsync-idswake",
	"com.apple.proactive.ActionPrediction.predictions",
	"com.apple.proactive.AppPrediction.predictions",
	"com.apple.proactive.ContextualActions.xpc",
	"com.apple.proactive.DefaultWidgetSuggester",
	"com.apple.proactive.FaceSuggestions.xpc",
	"com.apple.proactive.HomeScreenSuggestion.xpc",
	"com.apple.proactive.NotificationDigest.xpc",
	"com.apple.proactive.ProactiveSuggestionClientModel.xpc",
	"com.apple.proactive.SuggestedPages",
	"com.apple.proactive.UserEducationSuggestion.server-listener.xpc",
	"com.apple.proactive.appDirectory",
	"com.apple.proactive.appPreference.intentStreamUpdate",
	"com.apple.proactive.hero.AppPrediction.predictions",
	"com.apple.proactive.infoSuggestion.xpc",
	"com.apple.proactive.sleepSchedule",
	"com.apple.usernotifications.delegate.com.apple.ATXDebugNotifications",
	"com.apple.usernotifications.delegate.com.apple.Siri.ActionPredictionNotifications",
	NULL
};

static const char *const fairplay_services[] = {
	"com.apple.fairplayd",
	"com.apple.fairplayd.versioned",
	"com.apple.unfreed",
	NULL
};

static const char *const lskdd_services[] = {
	"com.apple.lskdd",
	NULL
};

static const char *const vmd_services[] = {
	"com.apple.voicemail.vmd",
	NULL
};

static const char *const axassets_services[] = {
	"com.apple.accessibility.axassetsd.service",
	NULL
};

static void
sink(const char *name)
{
	xpc_connection_t listener = xpc_connection_create_mach_service(name, dispatch_get_main_queue(), LISTENER);

	if (!listener) {
		printf("vince-sink: cannot check in %s\n", name);
		return;
	}
	xpc_connection_set_event_handler(listener, ^(xpc_object_t peer) {
		if (xpc_get_type(peer) != &_xpc_type_connection) {
			return;
		}
		xpc_connection_set_event_handler(peer, ^(xpc_object_t msg) {
			(void)msg;
		});
		xpc_connection_resume(peer);
		xpc_connection_cancel(peer);
	});
	xpc_connection_resume(listener);
}

int
main(int argc, char **argv)
{
	const char *const *list = NULL;

	setvbuf(stdout, NULL, _IOLBF, 0);
	if (argc > 0 && strstr(argv[0], "duetx")) {
		list = duet_services;
	} else if (argc > 0 && strstr(argv[0], "vincefpd")) {
		list = fairplay_services;
	} else if (argc > 0 && strstr(argv[0], "vlskd")) {
		list = lskdd_services;
	} else if (argc > 0 && strstr(argv[0], "vsvmd")) {
		list = vmd_services;
	} else if (argc > 0 && strstr(argv[0], "vsaxas")) {
		list = axassets_services;
	}
	printf("vince-sink: standing in for %s\n", argc > 0 ? argv[0] : "?");
	for (; list && *list; list++) {
		sink(*list);
	}
	dispatch_main();
	return 0;
}
