#pragma once
#import <Cocoa/Cocoa.h>
#include "focus.h"

// Chrome on macOS can place the three window controls in their own layer-0
// window. Recognize only the observed geometry, adjacent to its parent in
// this process's z-order. Never skip an arbitrary small window or panel.
static inline bool chromeControls(CGRect rect) {
    return rect.size.width == 66 && rect.size.height == 20;
}

static inline WindowKey candidate(pid_t pid, NSArray *windows) {
    CGRect controls = CGRectZero;
    for (NSDictionary *info in windows) {
        if ([info[(id)kCGWindowOwnerPID] intValue] != pid) continue;
        if (![info[(id)kCGWindowLayer] isEqual:@0]) break;
        CGRect rect = CGRectZero;
        NSDictionary *bounds = info[(id)kCGWindowBounds];
        if (bounds) CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)bounds, &rect);
        BOOL chrome = [info[(id)kCGWindowOwnerName] isEqual:@"Google Chrome"];
        if (!CGRectIsEmpty(controls)) {
            CGFloat x = controls.origin.x - rect.origin.x;
            CGFloat y = controls.origin.y - rect.origin.y;
            BOOL tabbed = x == 10 && y == 13;
            BOOL popup = x == 6 && y == 6;
            if (!chrome || !CGRectContainsRect(rect, controls) || !(tabbed || popup)) break;
        } else if (chrome && chromeControls(rect)) {
            controls = rect;
            continue;
        }
        return (WindowKey){pid, [info[(id)kCGWindowNumber] unsignedIntValue]};
    }
    return (WindowKey){0};
}
