#pragma once
#include <stdint.h>
#include <stdbool.h>

typedef struct TRSession TRSession;
TRSession *tr_create(uint32_t device, uint32_t stream, uint32_t channels, double rate, uint32_t stemCount);
bool tr_add(TRSession *, uint32_t index, const float *stereo, uint32_t frames, uint32_t left, uint32_t right, bool cue);
void tr_gain(TRSession *, uint32_t index, float value);
bool tr_start(TRSession *, uint32_t startFrame, const char *uid);
void tr_destroy(TRSession *);
uint32_t tr_position(TRSession *);
bool tr_fault(TRSession *);
bool tr_finished(TRSession *);
// Test only: drive the same callback without opening a device. Never call during hardware playback.
bool tr_render(TRSession *, uint32_t device, uint32_t channels, float *out, uint32_t frames);
bool tr_render_at(TRSession *, uint32_t device, uint32_t channels, float *out, uint32_t frames, uint64_t nowNS);

enum {
    TRFaultNone, TRFaultLayout, TRFaultDevice, TRFaultStall, TRFaultConfiguration,
    TRFaultRender, TRFaultStart
};
// Stop and drain on the control thread before taking the final snapshot.
void tr_end(TRSession *);
// One control-thread reader per session. No access to the device.
typedef struct {
    float peak, heldPeak;
    double squares, totalSquares;
} TRLevel;

typedef struct {
    uint64_t callbacks, renderedFrames, measuredFrames, stalls, maxGapNS;
    uint32_t device, buffers, channels, firstBytes, frames, faultCode;
    bool validLayout;
    TRLevel levels[64];
} TRDiagnostics;

void tr_snapshot(TRSession *, TRDiagnostics *);
TRLevel tr_level(const TRDiagnostics *, uint32_t index);
// Offline fixture for the same buffer handler. Rejects sessions used by HAL.
void tr_test_buffer(TRSession *, uint32_t device, uint32_t channels, float *out,
                    uint32_t frames, bool enabled, uint64_t nowNS);

// Set a frame-exact jump at a section boundary. Boundary zero cancels.
void tr_jump(TRSession *, uint32_t boundary, uint32_t destination, bool loop);
// One atomic read: jump count in high 32 bits, current frame in low 32 bits.
uint64_t tr_cursor(TRSession *);
