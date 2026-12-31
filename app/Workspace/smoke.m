// Separate libobs process. Never enumerate windows, start capture, or load user settings.
#import <Cocoa/Cocoa.h>
#include <obs-module.h>
#include <assert.h>

int main(int argc, char **argv) {
    @autoreleasepool {
        assert(argc == 3 && obs_startup("en-US", NULL, NULL));
        obs_module_t *module = NULL;
        assert(obs_open_module(&module, argv[1], argv[2]) == MODULE_SUCCESS);
        assert(obs_init_module(module));
        obs_source_t *source = obs_source_create_private("showtime_workspace", "Off-air", NULL);
        assert(source && obs_source_get_output_flags(source) == OBS_SOURCE_ASYNC_VIDEO);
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
