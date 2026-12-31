// Separate libobs process. Never enumerate windows, start capture, or load user settings.
#import <Cocoa/Cocoa.h>
#include <obs-module.h>
#include <assert.h>
#include "front.h"

int main(int argc, char **argv) {
    @autoreleasepool {
        NSDictionary *panel = @{(id)kCGWindowOwnerPID:@22, (id)kCGWindowLayer:@3, (id)kCGWindowNumber:@78};
        NSDictionary *report = @{(id)kCGWindowOwnerPID:@22, (id)kCGWindowLayer:@0, (id)kCGWindowNumber:@77};
        assert(candidate(22, @[report]).window == 77);
        NSArray *covered = @[panel, report];
        assert(candidate(22, covered).window == 0);
        NSDictionary *controls = @{(id)kCGWindowOwnerPID:@22, (id)kCGWindowLayer:@0,
            (id)kCGWindowNumber:@7945, (id)kCGWindowOwnerName:@"Google Chrome",
            (id)kCGWindowBounds:CFBridgingRelease(CGRectCreateDictionaryRepresentation(CGRectMake(54,90,66,20)))};
        NSDictionary *page = @{(id)kCGWindowOwnerPID:@22, (id)kCGWindowLayer:@0,
            (id)kCGWindowNumber:@7929, (id)kCGWindowOwnerName:@"Google Chrome",
            (id)kCGWindowBounds:CFBridgingRelease(CGRectCreateDictionaryRepresentation(CGRectMake(44,77,1401,901)))};
        NSArray *chrome = @[controls, page];
        assert(candidate(22, chrome).window == 7929);
        NSMutableDictionary *popup = controls.mutableCopy;
        popup[(id)kCGWindowBounds] = CFBridgingRelease(CGRectCreateDictionaryRepresentation(CGRectMake(200,200,66,20)));
        NSArray *unrelated = @[popup, page];
        assert(candidate(22, unrelated).window != 7929);
        NSMutableDictionary *popupControls = controls.mutableCopy;
        popupControls[(id)kCGWindowBounds] = CFBridgingRelease(CGRectCreateDictionaryRepresentation(CGRectMake(50,83,66,20)));
        NSArray *standalone = @[popupControls, page];
        assert(candidate(22, standalone).window == 7929);
        assert(argc == 3 && obs_startup("en-US", NULL, NULL));
        obs_module_t *module = NULL;
        assert(obs_open_module(&module, argv[1], argv[2]) == MODULE_SUCCESS);
        assert(obs_init_module(module));
        obs_source_t *source = obs_source_create_private("showtime_workspace", "Off-air", NULL);
        assert(source && obs_source_get_output_flags(source) == OBS_SOURCE_VIDEO);
        assert(obs_source_get_width(source) == 1920 && obs_source_get_height(source) == 1080);
        obs_properties_t *props = obs_source_properties(source);
        assert(obs_properties_get(props, "approve"));
        obs_property_t *clear = obs_properties_get(props, "blank");
        assert(clear);
        obs_property_button_clicked(clear, source);
        assert(!obs_source_get_frame(source));
        obs_properties_destroy(props);
        obs_source_release(source);
        obs_wait_for_destroy_queue();
        [[NSRunLoop mainRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
        obs_shutdown();
        puts("PASS: private video-only Workspace, controls, blank and shutdown");
    }
}
