#pragma once
#include <stdint.h>
#include <stdbool.h>

typedef struct { int pid; uint32_t window; } WindowKey;
typedef struct { WindowKey active, pending; uint64_t since; } Focus;
static inline bool same(WindowKey a, WindowKey b) { return a.pid == b.pid && a.window == b.window; }

static inline bool allowed(WindowKey key, const WindowKey *list, int count) {
    for (int i = 0; i < count; i++)
        if (key.pid > 0 && key.window && same(key, list[i])) return true;
    return false;
}

// Times in monotonic milliseconds. Unknown focus holds the last approved feed.
static inline void follow(Focus *state, WindowKey front, const WindowKey *approved, int count, uint64_t now) {
    if (!allowed(state->active, approved, count)) state->active = (WindowKey){0};
    if (!allowed(front, approved, count) || same(front, state->active)) {
        state->pending = (WindowKey){0};
    } else if (!same(front, state->pending) || now < state->since) {
        state->pending = front;
        state->since = now;
    } else if (now - state->since >= 250) {
        state->active = front;
        state->pending = (WindowKey){0};
    }
}
