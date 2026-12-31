#pragma once
#import <Cocoa/Cocoa.h>
#include "focus.h"

static inline WindowKey candidate(pid_t pid, NSArray *windows) {
    for (NSDictionary *info in windows) {
        if ([info[(id)kCGWindowOwnerPID] intValue] != pid) continue;
        // Never look through a floating panel to a report beneath it.
        if ([info[(id)kCGWindowLayer] isEqual:@0])
            return (WindowKey){pid, [info[(id)kCGWindowNumber] unsignedIntValue]};
        break;
    }
    return (WindowKey){0};
}
