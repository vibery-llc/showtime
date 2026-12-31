#include "TracksHAL.h"
#include <stdlib.h>
#include <stdatomic.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include <sched.h>
#include <CoreAudio/CoreAudio.h>

typedef struct {
    float *samples;
    uint32_t frames, left, right;
    bool cue;
    _Atomic float gain;
} Stem;

// HAL is the sole producer, the control thread the sole consumer. Each owns
// one slot. Exchange the spare slot (low two bits) with a fresh-data flag.
// A slow reader skips intermediate blocks, never totals or held peaks.
enum { FRESH = 4, SLOT = 3 };
_Static_assert(ATOMIC_INT_LOCK_FREE == 2 && ATOMIC_LLONG_LOCK_FREE == 2,
               "Lock-free HAL counters required");
typedef struct {
    TRDiagnostics cumulative, slots[3];
    uint32_t writer, reader;
    _Atomic uint32_t spare, reason;
} Meters;

struct TRSession {
    Meters meters;
    uint32_t device, stream, channels, count, length, loaded;
    double rate;
    _Atomic uint64_t cursor;
    uint32_t rendered;
    _Atomic uint64_t lastNS, jump;
    _Atomic bool fault, enabled, stopping;
    AudioDeviceIOProcID proc;
    uintptr_t token;
    uint32_t watched, blockFrames;
    bool started;
    Stem stems[];
};
TRSession *tr_create(uint32_t device, uint32_t stream, uint32_t channels, double rate, uint32_t stemCount) {
    if (!device || !stream || channels < 3 || channels > 64 || !isfinite(rate) ||
        rate <= 0 || !stemCount) return NULL;
    TRSession *s = calloc(1, sizeof(TRSession) + stemCount * sizeof(Stem));
    if (!s) return NULL;
    s->meters.reader = 1;
    s->meters.spare = 2;
    s->device = device;
    s->stream = stream;
    s->channels = channels;
    s->count = stemCount;
    s->rate = rate;
    return s;
}
bool tr_add(TRSession *s, uint32_t index, const float *stereo, uint32_t frames, uint32_t left, uint32_t right, bool cue) {
    if (!s || s->fault) return false;
    if (index >= s->count || !stereo || !frames || s->token ||
        left >= s->channels || right >= s->channels || (!cue && left == right) ||
        (cue && left != right && !(s->channels == 24 && left == 18 && right == 19))) goto fail;
    for (uint32_t i = 0; i < s->count; i++) {
        Stem *other = &s->stems[i];
        if (!other->samples || cue == other->cue) continue;
        if (left == other->left || left == other->right ||
            right == other->left || right == other->right) goto fail;
    }
    Stem *stem = &s->stems[index];
    if (stem->samples) goto fail;
    size_t bytes = sizeof(float) * 2 * frames;
    stem->samples = malloc(bytes);
    if (!stem->samples) goto fail;
    memcpy(stem->samples, stereo, bytes);
    stem->frames = frames;
    stem->left = left;
    stem->right = right;
    stem->cue = cue;
    stem->gain = 1;
    if (s->length < frames) s->length = frames;
    s->loaded++;
    return true;
fail:
    s->fault = true;
    return false;
}

void tr_gain(TRSession *s, uint32_t index, float value) {
    if (!s) return;
    if (index >= s->count || !isfinite(value) || value < 0 || value > 1) {
        s->fault = true;
        return;
    }
    s->stems[index].gain = value;
}

void tr_jump(TRSession *s, uint32_t boundary, uint32_t destination, bool loop) {
    if (!s) return;
    // USB snapshots are capped at 2^24 frames. Bit 31 marks a persistent loop.
    s->jump = boundary && boundary <= s->length && destination < s->length &&
              destination < (1U << 31) && (!loop || destination < boundary)
        ? ((uint64_t)boundary << 32) | ((uint64_t)loop << 31) | destination : 0;
}

uint64_t tr_cursor(TRSession *s) { return s ? s->cursor : 0; }
uint32_t tr_position(TRSession *s) { return (uint32_t)tr_cursor(s); }
bool tr_fault(TRSession *s) { return !s || s->fault; }
bool tr_finished(TRSession *s) { return s && tr_position(s) >= s->length; }

static void mixSpan(TRSession *s, float *out, uint32_t pos, uint32_t n) {
    for (uint32_t i = 0; i < s->count; i++) {
        const Stem *stem = &s->stems[i];
        float gain = stem->gain;
        if (!gain || pos >= stem->frames) continue;
        uint32_t limit = n < stem->frames - pos ? n : stem->frames - pos;
        const float *src = stem->samples + 2 * (size_t)pos;
        for (uint32_t j = 0; j < limit; j++, src += 2) {
            float *dst = out + (size_t)j * s->channels;
            if (stem->cue) {
                float mono = (src[0] + src[1]) * 0.5f * gain;
                dst[stem->left] += mono;
                if (stem->right != stem->left) dst[stem->right] += mono;
            } else {
                dst[stem->left] += src[0] * gain;
                dst[stem->right] += src[1] * gain;
            }
        }
    }
}

bool tr_render(TRSession *s, uint32_t device, uint32_t channels, float *out, uint32_t frames) {
    size_t samples = (size_t)channels * frames;
    if (out) memset(out, 0, samples * sizeof(float));
    if (!s) return false;
    if (!out || !frames || s->fault || device != s->device || channels != s->channels ||
        s->loaded != s->count) goto fail;
    // Consume an immutable cue for each span. No allocation, locks, or control-thread
    // callbacks. A one-shot may only clear itself, never a newly queued command.
    uint64_t cursor = s->cursor;
    uint32_t pos = (uint32_t)cursor, jumps = cursor >> 32, rendered = 0;
    while (rendered < frames && pos < s->length) {
        uint64_t cue = s->jump;
        uint32_t boundary = cue >> 32;
        bool pending = boundary > pos;
        uint32_t n = (pending ? boundary : s->length) - pos;
        if (n > frames - rendered) n = frames - rendered;
        mixSpan(s, out + (size_t)rendered * channels, pos, n);
        pos += n;
        rendered += n;
        if (pending && pos == boundary) {
            bool loop = cue & (1ULL << 31);
            uint32_t target = cue & 0x7fffffff;
            if (loop ? s->jump == cue : atomic_compare_exchange_strong(&s->jump, &cue, 0)) {
                pos = target;
                jumps++;
            }
        }
    }
    for (size_t i = 0; i < samples; i++) {
        if (!isfinite(out[i])) goto fail;
        // Largest Float32 below 10^(-5/20). Unity until the post-sum sample ceiling.
        const float ceiling = 0.56234127f;
        out[i] = fmaxf(-ceiling, fminf(ceiling, out[i]));
    }
    if (s->fault) goto fail;
    s->cursor = ((uint64_t)jumps << 32) | pos;
    s->rendered = rendered;
    return true;
fail:
    s->fault = true;
    if (out) memset(out, 0, samples * sizeof(float));
    return false;
}

// Only one hardware session can be active. HAL may deliver late callbacks after
// unplug. Pass an opaque generation instead of letting HAL retain a freed pointer.
// Unpublish before teardown and wait for any readers on the control thread only.
static _Atomic(TRSession *) active;
static _Atomic uint32_t readers;
static _Atomic uintptr_t generation;

static TRSession *acquire(void *token) {
    readers++;
    TRSession *s = active;
    return s && s->token == (uintptr_t)token ? s : NULL;
}

static void recordFault(TRSession *s, uint32_t reason) {
    uint32_t none = TRFaultNone;
    atomic_compare_exchange_strong(&s->meters.reason, &none, reason);
}

static void publish(TRSession *s, uint32_t device, AudioBufferList *output, const float *samples,
                    uint32_t frames, uint32_t rendered) {
    Meters *m = &s->meters;
    TRDiagnostics *d = &m->cumulative;
    d->callbacks++;
    d->device = device;
    d->buffers = output ? output->mNumberBuffers : 0;
    d->firstBytes = d->buffers ? output->mBuffers[0].mDataByteSize : 0;
    d->channels = 0;
    for (uint32_t i = 0; i < d->buffers; ++i) d->channels += output->mBuffers[i].mNumberChannels;
    d->validLayout = samples != NULL;
    d->frames = frames;
    d->renderedFrames += rendered;
    d->measuredFrames += frames;
    for (uint32_t c = 0; c < s->channels; ++c) {
        d->levels[c].peak = 0;
        d->levels[c].squares = 0;
    }
    // Meter only a validated, post-limit buffer, including startup and tail zeros.
    for (uint32_t j = 0; j < frames; ++j) {
        for (uint32_t c = 0; c < s->channels; ++c) {
            TRLevel *level = &d->levels[c];
            float sample = *samples++;
            float magnitude = fabsf(sample);
            if (magnitude > level->peak) level->peak = magnitude;
            level->squares += (double)sample * sample;
        }
    }
    for (uint32_t c = 0; c < s->channels; ++c) {
        TRLevel *level = &d->levels[c];
        if (level->peak > level->heldPeak) level->heldPeak = level->peak;
        level->totalSquares += level->squares;
    }
    m->slots[m->writer] = *d;
    m->writer = atomic_exchange(&m->spare, m->writer | FRESH) & SLOT;
}

static OSStatus changed(AudioObjectID id, UInt32 count, const AudioObjectPropertyAddress *a, void *token) {
    TRSession *s = acquire(token);
    if (s && !s->stopping) {
        recordFault(s, TRFaultConfiguration);
        s->fault = true;
    }
    readers--;
    return noErr;
}

static void processOutput(TRSession *s, AudioDeviceID device, AudioBufferList *output,
                          uint32_t blockFrames, bool enabled, uint64_t nowNS) {
    if (s) s->rendered = 0;
    AudioBuffer *b = output && output->mNumberBuffers == 1 ? output->mBuffers : NULL;
    if (s && device == s->device && b && b->mData && b->mNumberChannels == s->channels && b->mDataByteSize ==
        (size_t)blockFrames * s->channels * sizeof(float)) {
        if (enabled) {
            uint64_t previous = s->lastNS;
            TRDiagnostics *d = &s->meters.cumulative;
            if (previous && nowNS >= previous && nowNS - previous > d->maxGapNS)
                d->maxGapNS = nowNS - previous;
            if (!tr_render_at(s, device, b->mNumberChannels, b->mData, blockFrames, nowNS)) {
                if (s->stopping) {
                    // An intentional stop invalidates in-flight audio, not a render error.
                } else if (!nowNS || (previous && (nowNS < previous || nowNS - previous > 1000000000ULL))) {
                    d->stalls++;
                    recordFault(s, TRFaultStall);
                } else recordFault(s, TRFaultRender);
            }
        } else {
            memset(b->mData, 0, b->mDataByteSize);
        }
        publish(s, device, output, b->mData, blockFrames, s->rendered);
    } else {
        if (s) {
            recordFault(s, device != s->device ? TRFaultDevice : TRFaultLayout);
            s->fault = true;
        }
        for (UInt32 i = 0; output && i < output->mNumberBuffers; i++) {
            AudioBuffer *buffer = &output->mBuffers[i];
            if (buffer->mData) memset(buffer->mData, 0, buffer->mDataByteSize);
        }
        if (s) publish(s, device, output, NULL, 0, 0);
    }
}

void tr_test_buffer(TRSession *s, uint32_t device, uint32_t channels, float *out,
                    uint32_t frames, bool enabled, uint64_t nowNS) {
    if (!s || s->token) return;
    AudioBufferList list = { .mNumberBuffers = 1, .mBuffers = {{channels, channels * frames * 4, out}} };
    processOutput(s, device, &list, frames, enabled, nowNS);
}

void tr_snapshot(TRSession *s, TRDiagnostics *out) {
    Meters *m = &s->meters;
    if (atomic_load(&m->spare) & FRESH)
        m->reader = atomic_exchange(&m->spare, m->reader) & SLOT;
    *out = m->slots[m->reader];
    out->faultCode = atomic_load(&m->reason);
}

TRLevel tr_level(const TRDiagnostics *d, uint32_t i) {
    return i < 64 ? d->levels[i] : (TRLevel){0};
}

static OSStatus outputProc(AudioDeviceID device, const AudioTimeStamp *now,
                          const AudioBufferList *input, const AudioTimeStamp *inTime,
                          AudioBufferList *output, const AudioTimeStamp *outTime, void *token) {
    TRSession *s = acquire(token);
    // Start publishes lastNS before enabling. Sample the clock only after observing it.
    bool enabled = s && s->enabled;
    uint64_t nowNS = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    processOutput(s, device, output, s ? s->blockFrames : 0, enabled, nowNS);
    readers--;
    return noErr;
}

#define GLOBAL(selector) {selector, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain}
static const AudioObjectPropertyAddress watches[] = {
    GLOBAL(kAudioDevicePropertyDeviceIsAlive),
    GLOBAL(kAudioDevicePropertyNominalSampleRate),
    GLOBAL(kAudioDevicePropertyBufferFrameSize),
    {kAudioDevicePropertyStreams, kAudioObjectPropertyScopeOutput, kAudioObjectPropertyElementMain},
    GLOBAL(kAudioStreamPropertyPhysicalFormat),
    GLOBAL(kAudioStreamPropertyVirtualFormat),
    GLOBAL(kAudioDevicePropertyDeviceUID)
};

static AudioObjectID watchedID(TRSession *s, unsigned i) {
    return watches[i].mSelector == kAudioStreamPropertyPhysicalFormat ||
           watches[i].mSelector == kAudioStreamPropertyVirtualFormat ? s->stream : s->device;
}

static bool readExact(AudioObjectID id, AudioObjectPropertyAddress a, void *dst, UInt32 size) {
    UInt32 bytes = 0;
    return AudioObjectGetPropertyDataSize(id, &a, 0, NULL, &bytes) == noErr && bytes == size &&
           AudioObjectGetPropertyData(id, &a, 0, NULL, &bytes, dst) == noErr && bytes == size;
}

static bool sameUID(TRSession *s, const char *uid) {
    CFStringRef actual = NULL;
    if (!readExact(s->device, (AudioObjectPropertyAddress)GLOBAL(kAudioDevicePropertyDeviceUID),
                   &actual, sizeof actual) || !actual) return false;
    CFStringRef expected = CFStringCreateWithCString(NULL, uid, kCFStringEncodingUTF8);
    bool match = expected && CFEqual(expected, actual);
    if (expected) CFRelease(expected);
    CFRelease(actual);
    return match;
}

static bool validFormat(TRSession *s, const char *uid) {
    UInt32 alive, stream, transport, frames;
    Float64 rate;
    AudioStreamBasicDescription f, physical;
    return sameUID(s, uid) &&
        readExact(s->device, (AudioObjectPropertyAddress)GLOBAL(kAudioDevicePropertyTransportType),
                     &transport, sizeof transport) && transport == kAudioDeviceTransportTypeUSB &&
        readExact(s->device, watches[0], &alive, sizeof alive) && alive == 1 &&
        readExact(s->device, watches[1], &rate, sizeof rate) && rate == s->rate &&
        readExact(s->device, watches[2], &frames, sizeof frames) && frames == s->blockFrames &&
        readExact(s->device, watches[3], &stream, sizeof stream) && stream == s->stream &&
        readExact(stream, watches[4], &physical, sizeof physical) &&
        physical.mChannelsPerFrame == s->channels && physical.mSampleRate == rate &&
        readExact(stream, watches[5], &f, sizeof f) && f.mSampleRate == rate &&
        f.mChannelsPerFrame == s->channels && f.mFormatID == kAudioFormatLinearPCM &&
        f.mFormatFlags == kAudioFormatFlagsNativeFloatPacked && f.mBitsPerChannel == 32 &&
        f.mBytesPerFrame == s->channels * sizeof(float) && f.mFramesPerPacket == 1 &&
        f.mBytesPerPacket == f.mBytesPerFrame;
}

void tr_end(TRSession *s) {
    s->stopping = true;
    s->enabled = false;
    s->fault = true;
    TRSession *expected = s;
    if (!atomic_compare_exchange_strong(&active, &expected, NULL)) return;
    if (s->started) AudioDeviceStop(s->device, s->proc);
    if (s->proc) AudioDeviceDestroyIOProcID(s->device, s->proc);
    while (s->watched) {
        unsigned i = --s->watched;
        AudioObjectRemovePropertyListener(watchedID(s, i), &watches[i], changed, (void *)s->token);
    }
    while (readers) sched_yield();
}

bool tr_start(TRSession *s, uint32_t startFrame, const char *uid) {
    if (!s || !uid || !*uid || s->fault || s->token || startFrame >= s->length || s->loaded != s->count) return false;
    s->token = ++generation;
    s->cursor = startFrame;
    TRSession *expected = NULL;
    if (!atomic_compare_exchange_strong(&active, &expected, s)) goto fail;
    for (unsigned i = 0; i < sizeof watches / sizeof watches[0]; i++) {
        if (AudioObjectAddPropertyListener(watchedID(s, i), &watches[i], changed,
                                           (void *)s->token) != noErr) goto fail;
        s->watched++;
    }
    if (!readExact(s->device, watches[2], &s->blockFrames, sizeof s->blockFrames) ||
        !s->blockFrames || !validFormat(s, uid) || s->fault) goto fail;
    if (AudioDeviceCreateIOProcID(s->device, outputProc, (void *)s->token, &s->proc) != noErr)
        goto fail;
    if (!validFormat(s, uid) || s->fault || AudioDeviceStart(s->device, s->proc) != noErr) goto fail;
    s->started = true;
    // HAL can call outputProc before Start returns. No samples leave until
    // the identity and stream layout have been checked again after startup.
    if (!validFormat(s, uid) || s->fault) goto fail;
    s->lastNS = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    s->enabled = true;
    return true;
fail:
    recordFault(s, TRFaultStart);
    s->fault = true;
    tr_end(s);
    return false;
}

void tr_destroy(TRSession *s) {
    if (!s) return;
    tr_end(s);
    for (uint32_t i = 0; i < s->count; i++) free(s->stems[i].samples);
    free(s);
}

bool tr_render_at(TRSession *s, uint32_t device, uint32_t channels, float *out, uint32_t frames, uint64_t nowNS) {
    if (!s) return tr_render(NULL, device, channels, out, frames);
    uint64_t previous = atomic_exchange(&s->lastNS, nowNS);
    if (!nowNS || (previous && (nowNS < previous || nowNS - previous > 1000000000ULL))) {
        s->fault = true;
    }
    return tr_render(s, device, channels, out, frames);
}
