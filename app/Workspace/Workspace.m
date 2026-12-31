#import <Cocoa/Cocoa.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#include <obs-module.h>
#include <util/platform.h>
#include "front.h"

OBS_DECLARE_MODULE()

enum { MaxWindows = 2 };

static WindowKey frontWindow(pid_t pid) {
    NSArray *windows = CFBridgingRelease(CGWindowListCopyWindowInfo(
        kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID));
    return candidate(pid, windows);
}

@interface STFeed : NSObject
@property WindowKey key;
@property(strong) SCStream *stream;
@property(strong) id pixelBuffer;
@end
@implementation STFeed
@end

// All capture state belongs to the main queue. OBS owns a separate reference
// to the controller and may destroy the source from its own worker thread.
@interface STWorkspace : NSObject <SCStreamDelegate, SCStreamOutput>
- (void)render;
- (void)choose;
- (void)blank;
- (void)detach;
@end

@implementation STWorkspace {
    // Shared with the OBS render thread under the controller lock.
    id _currentImage;
    BOOL _dirty;
    gs_texture_t *_texture;
    NSMutableArray<STFeed *> *_feeds;
    NSTimer *_timer;
    Focus _focus;
    NSUInteger _generation;
    BOOL _choosing;
    BOOL _loggedFrame;
}

- (instancetype)init {
    if ((self = [super init])) _feeds = [NSMutableArray array];
    return self;
}

- (void)publish:(STFeed *)feed {
    @synchronized (self) {
        _currentImage = feed.pixelBuffer;
        _dirty = YES;
    }
}

// Upload on demand, including when the scene becomes visible after a long
// idle period. A missing frame or failed upload must never draw old pixels.
- (void)render {
    @synchronized (self) {
        CVPixelBufferRef image = (__bridge CVPixelBufferRef)_currentImage;
        if (!image) return;
        if (_dirty) {
            if (!_texture) _texture = gs_texture_create(1920, 1080, GS_BGRA, 1, NULL, GS_DYNAMIC);
            if (!_texture || CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly) != kCVReturnSuccess)
                return;
            uint8_t *src = CVPixelBufferGetBaseAddress(image), *dst = NULL;
            size_t stride = CVPixelBufferGetBytesPerRow(image);
            uint32_t pitch = 0;
            if (src && stride >= 1920 * 4 && gs_texture_map(_texture, &dst, &pitch)) {
                if (dst && pitch >= 1920 * 4) {
                    for (size_t row = 0; row < 1080; row++)
                        memcpy(dst + row * pitch, src + row * stride, 1920 * 4);
                    _dirty = NO;
                }
                gs_texture_unmap(_texture);
            }
            CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
        }
        if (!_dirty) obs_source_draw(_texture, 0, 0, 1920, 1080, false);
    }
}

- (void)tick {
    WindowKey keys[MaxWindows] = {0};
    int count = 0;
    for (STFeed *feed in _feeds) keys[count++] = feed.key;
    WindowKey previous = _focus.active;
    pid_t pid = NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier;
    WindowKey front = {0};
    for (STFeed *feed in _feeds) {
        if (feed.key.pid != pid) continue;
        front = frontWindow(pid);
        break;
    }
    follow(&_focus, front, keys, count, os_gettime_ns() / 1000000);
    if (same(previous, _focus.active)) return;
    blog(LOG_INFO, "[SHOWTIME Workspace] Switched to approved window");
    for (STFeed *feed in _feeds)
        if (same(feed.key, _focus.active)) [self publish:feed];
}

- (void)removeStream:(SCStream *)stream {
    for (STFeed *feed in _feeds.copy) {
        if (feed.stream != stream) continue;
        [_feeds removeObject:feed];
        if (same(_focus.active, feed.key)) {
            _focus.active = (WindowKey){0};
            [self publish:nil];
        }
        if (same(_focus.pending, feed.key)) _focus.pending = (WindowKey){0};
        [stream stopCaptureWithCompletionHandler:nil];
    }
    if (!_feeds.count) {
        [_timer invalidate];
        _timer = nil;
    }
}

- (void)blank {
    ++_generation;
    _loggedFrame = NO;
    for (STFeed *feed in _feeds.copy) [self removeStream:feed.stream];
    _focus = (Focus){0};
    [self publish:nil];
}

- (void)detach {
    if (_texture) {
        obs_enter_graphics();
        gs_texture_destroy(_texture);
        obs_leave_graphics();
    }
    dispatch_async(dispatch_get_main_queue(), ^{ [self blank]; });
}

- (void)stream:(SCStream *)stream didStopWithError:(NSError *)error {
    dispatch_async(dispatch_get_main_queue(), ^{ [self removeStream:stream]; });
}

- (void)stream:(SCStream *)stream didOutputSampleBuffer:(CMSampleBufferRef)sample
        ofType:(SCStreamOutputType)type {
    if (type != SCStreamOutputTypeScreen || !CMSampleBufferIsValid(sample)) return;
    NSArray *attachments = (__bridge NSArray *)CMSampleBufferGetSampleAttachmentsArray(sample, false);
    NSNumber *status = attachments.firstObject[SCStreamFrameInfoStatus];
    if (!status || status.integerValue == SCFrameStatusIdle) return;
    if (status.integerValue == SCFrameStatusStopped) {
        [self removeStream:stream];
        return;
    }
    BOOL hasPixels = status.integerValue == SCFrameStatusStarted || status.integerValue == SCFrameStatusComplete;
    for (STFeed *feed in _feeds) {
        if (feed.stream != stream) continue;
        CVPixelBufferRef image = CMSampleBufferGetImageBuffer(sample);
        feed.pixelBuffer = hasPixels && image
            && CVPixelBufferGetWidth(image) == 1920 && CVPixelBufferGetHeight(image) == 1080
            && CVPixelBufferGetPixelFormatType(image) == kCVPixelFormatType_32BGRA ? (__bridge id)image : nil;
        if (!_loggedFrame && feed.pixelBuffer) {
            blog(LOG_INFO, "[SHOWTIME Workspace] First capture frame received");
            _loggedFrame = YES;
        }
        if (same(feed.key, _focus.active)) [self publish:feed];
    }
}

- (void)approve:(SCWindow *)window {
    WindowKey key = {window.owningApplication.processID, window.windowID};
    if (!key.pid || !key.window || _feeds.count >= MaxWindows) return;
    for (STFeed *item in _feeds) if (same(item.key, key)) return;
    SCContentFilter *filter = [[SCContentFilter alloc] initWithDesktopIndependentWindow:window];
    SCStreamConfiguration *config = [SCStreamConfiguration new];
    config.width = 1920;
    config.height = 1080;
    config.scalesToFit = YES;
    config.preservesAspectRatio = YES;
    config.backgroundColor = NSColor.blackColor.CGColor;
    config.pixelFormat = kCVPixelFormatType_32BGRA;
    config.minimumFrameInterval = CMTimeMake(1, 30);
    config.queueDepth = 4;
    config.capturesAudio = NO;
    STFeed *feed = [STFeed new];
    feed.key = key;
    feed.stream = [[SCStream alloc] initWithFilter:filter configuration:config delegate:self];
    NSError *error = nil;
    if (![feed.stream addStreamOutput:self type:SCStreamOutputTypeScreen
                   sampleHandlerQueue:dispatch_get_main_queue() error:&error]) {
        NSBeep();
        return;
    }
    [_feeds addObject:feed];
    blog(LOG_INFO, "[SHOWTIME Workspace] Approved window for this session");
    __weak STWorkspace *owner = self;
    [feed.stream startCaptureWithCompletionHandler:^(NSError *failure) {
        if (failure) dispatch_async(dispatch_get_main_queue(), ^{
            [owner removeStream:feed.stream];
        });
    }];
    if (!_timer) {
        _timer = [NSTimer scheduledTimerWithTimeInterval:0.1 repeats:YES block:^(NSTimer *timer) {
            [owner tick];
        }];
    }
}

- (void)choose {
    if (_choosing) return;
    _choosing = YES;
    NSUInteger generation = _generation;
    [SCShareableContent getShareableContentExcludingDesktopWindows:YES onScreenWindowsOnly:YES
        completionHandler:^(SCShareableContent *content, NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_choosing = NO;
            if (generation != self->_generation) return;
            NSAlert *alert = [NSAlert new];
            NSPopUpButton *menu = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(0, 0, 410, 30) pullsDown:NO];
            for (SCWindow *window in content.windows) {
                SCRunningApplication *app = window.owningApplication;
                if (!app || window.windowLayer != 0 || !window.isOnScreen ||
                    ![@[@"com.mitchellh.ghostty", @"com.google.Chrome"] containsObject:app.bundleIdentifier]) continue;
                if ([app.bundleIdentifier isEqual:@"com.google.Chrome"] && chromeControls(window.frame)) continue;
                BOOL exists = NO;
                for (STFeed *feed in self->_feeds) if (feed.key.window == window.windowID) exists = YES;
                if (exists) continue;
                [menu addItemWithTitle:[NSString stringWithFormat:@"%@ · %u · %@", app.applicationName,
                                        window.windowID, window.title ?: @""]];
                menu.lastItem.representedObject = window;
            }
            if (self->_feeds.count >= MaxWindows || !menu.numberOfItems) {
                alert.messageText = self->_feeds.count >= MaxWindows ? @"Two windows approved. Blank to reset."
                    : error ? @"Check OBS Screen Recording permission." : @"Open another Ghostty or Chrome window first.";
                [alert runModal];
                return;
            }
            alert.messageText = @"Share one window for this session?";
            alert.informativeText = @"Every tab, pane and new page in this window can appear. The last approved feed stays live when you switch away.";
            alert.accessoryView = menu;
            [alert addButtonWithTitle:@"Cancel"];
            [alert addButtonWithTitle:@"Approve window"];
            if ([alert runModal] == NSAlertSecondButtonReturn && generation == self->_generation)
                [self approve:menu.selectedItem.representedObject];
        });
    }];
}
@end

static const char *name(void *unused) { return "SHOWTIME Workspace"; }
static void *create(obs_data_t *settings, obs_source_t *source) {
    return (__bridge_retained void *)[STWorkspace new];
}
static void destroy(void *data) {
    STWorkspace *owner = CFBridgingRelease(data);
    [owner detach];
}
static bool choose(obs_properties_t *props, obs_property_t *property, void *data) {
    STWorkspace *owner = (__bridge STWorkspace *)data;
    dispatch_async(dispatch_get_main_queue(), ^{ [owner choose]; });
    return false;
}
static bool blank(obs_properties_t *props, obs_property_t *property, void *data) {
    STWorkspace *owner = (__bridge STWorkspace *)data;
    if (NSThread.isMainThread) [owner blank];
    else dispatch_async(dispatch_get_main_queue(), ^{ [owner blank]; });
    return false;
}
static obs_properties_t *properties(void *data) {
    obs_properties_t *props = obs_properties_create();
    obs_properties_add_text(props, "warning", "Focus an approved window to show it. All tabs and panes are included. Switching away keeps it live.", OBS_TEXT_INFO);
    obs_properties_add_button2(props, "approve", "Approve Ghostty or Chrome window…", choose, NULL);
    obs_properties_add_button2(props, "blank", "Blank and forget both windows", blank, NULL);
    return props;
}
static uint32_t width(void *data) { return 1920; }
static uint32_t height(void *data) { return 1080; }
static void render(void *data, gs_effect_t *effect) {
    [(__bridge STWorkspace *)data render];
}
bool obs_module_load(void) {
    struct obs_source_info info = {
        .id = "showtime_workspace", .type = OBS_SOURCE_TYPE_INPUT,
        .output_flags = OBS_SOURCE_VIDEO, .get_width = width, .get_height = height,
        .video_render = render, .get_name = name,
        .create = create, .destroy = destroy, .get_properties = properties,
    };
    obs_register_source(&info);
    return true;
}
