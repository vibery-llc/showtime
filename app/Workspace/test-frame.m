#import <obs-module.h>
#include <assert.h>
// Simulate GPU memory and a failed texture upload. The source still receives
// real CoreMedia buffers. There is no window capture or display access.
static uint8_t pixels[1080][1920 * 4];
static unsigned calls, last;
static bool fail;
#define gs_texture_create(...) ((gs_texture_t *)pixels)
#define gs_texture_map(texture, dst, pitch) (!fail && (*(dst) = pixels[0], *(pitch) = sizeof pixels[0], true))
#define gs_texture_unmap(texture) ((void)0)
#define obs_source_draw(...) do { calls++; last = pixels[0][0]; } while (0)
#import "Workspace.m"
@interface FakeStream : NSObject
@end
@implementation FakeStream
- (void)stopCaptureWithCompletionHandler:(id)unused {}
@end
int main() {
 @autoreleasepool {
    STWorkspace *controller = [STWorkspace new];
    STFeed *feed = [STFeed new];
    feed.stream = (id)[FakeStream new];
    feed.key = (WindowKey){88,99};
    [[controller valueForKey:@"feeds"] addObject:feed];
    Focus state = {.active = feed.key};
    [controller setValue:[NSValue valueWithBytes:&state objCType:@encode(Focus)] forKey:@"focus"];
    CVPixelBufferRef image;
    assert(CVPixelBufferCreate(NULL,1920,1080,kCVPixelFormatType_32BGRA,NULL,&image)==0);
    CVPixelBufferLockBaseAddress(image,0);
    memset(CVPixelBufferGetBaseAddress(image),123,CVPixelBufferGetDataSize(image));
    CVPixelBufferUnlockBaseAddress(image,0);
    CMVideoFormatDescriptionRef format;
    assert(!CMVideoFormatDescriptionCreateForImageBuffer(NULL,image,&format));
    CMSampleBufferRef sample;
    CMSampleTimingInfo time = {kCMTimeInvalid,kCMTimeZero,kCMTimeInvalid};
    assert(!CMSampleBufferCreateReadyWithImageBuffer(NULL,image,format,&time,&sample));
    NSArray *attrs = (__bridge NSArray *)CMSampleBufferGetSampleAttachmentsArray(sample,true);
    attrs.firstObject[SCStreamFrameInfoStatus] = @(SCFrameStatusComplete);
    [controller stream:feed.stream didOutputSampleBuffer:sample ofType:SCStreamOutputTypeScreen];
    [controller render];
    assert(last == 123 && calls == 1);
    [controller blank];
    [controller stream:feed.stream didOutputSampleBuffer:sample ofType:SCStreamOutputTypeScreen];
    [controller render];
    assert(calls == 1);

    // A newly approved static window arrives before OBS renders again.
    STFeed *next = [STFeed new];
    next.stream = (id)[FakeStream new];
    next.key = (WindowKey){55,66};
    [[controller valueForKey:@"feeds"] addObject:next];
    state.active = next.key;
    [controller setValue:[NSValue valueWithBytes:&state objCType:@encode(Focus)] forKey:@"focus"];
    CVPixelBufferLockBaseAddress(image,0);
    memset(CVPixelBufferGetBaseAddress(image),42,CVPixelBufferGetDataSize(image));
    CVPixelBufferUnlockBaseAddress(image,0);
    attrs.firstObject[SCStreamFrameInfoStatus] = @(SCFrameStatusStarted);
    [controller stream:next.stream didOutputSampleBuffer:sample ofType:SCStreamOutputTypeScreen];
    attrs.firstObject[SCStreamFrameInfoStatus] = @(SCFrameStatusIdle);
    [controller stream:next.stream didOutputSampleBuffer:sample ofType:SCStreamOutputTypeScreen];
    fail = true;
    [controller render];
    assert(calls == 1);
    fail = false;
    [controller render];
    BOOL recovered = calls == 2 && last == 42;
    attrs.firstObject[SCStreamFrameInfoStatus] = @(SCFrameStatusStopped);
    [controller stream:next.stream didOutputSampleBuffer:sample ofType:SCStreamOutputTypeScreen];
    attrs.firstObject[SCStreamFrameInfoStatus] = @(SCFrameStatusComplete);
    [controller stream:next.stream didOutputSampleBuffer:sample ofType:SCStreamOutputTypeScreen];
    unsigned previous = calls;
    [controller render];
    BOOL revoked = previous == calls && [[controller valueForKey:@"feeds"] count] == 0;
    if (!recovered) fprintf(stderr, "Missing first static frame after idle\n");
    if (!revoked) fprintf(stderr, "Stopped feed remained approved\n");
    assert(recovered && revoked);
    [controller blank];
    CFRelease(sample); CFRelease(format); CFRelease(image);
    puts("PASS: synthetic frame, blank, late callback, failed upload and static recovery");
 }
}
