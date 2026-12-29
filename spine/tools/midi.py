"""MIDI for the presenter, through macOS CoreMIDI, with no packages to install.

At a typical church, ProPresenter sends a MIDI note to Lightkey on the Lighting Mac when certain slides
go live, over a macOS network MIDI session (Audio MIDI Setup > MIDI Network Setup). A network
session shows up in CoreMIDI as one source and one destination named after the session, so the
presenter sends to it like any other MIDI port. The Tracks laptop sends notes the other way to
move the lyrics; the presenter listens on the input chosen in its settings.

CoreMIDI is reached with ctypes. On a computer without it (Linux, the tests) open() returns None
and the presenter says MIDI is not available.
"""
import ctypes
import platform
import threading
import time

COREMIDI = "/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI"
COREFOUNDATION = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
UTF8 = 0x08000100
NOTE_OFF_AFTER = 0.08   # seconds between a cue's note on and its note off
RECONNECT_EVERY = 3.0   # seconds between looks for the chosen input, which may come and go

ReadProc = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


def matches(chosen, name):
    """A port is chosen by name. A name typed by hand may be part of the full name
    ("lightkey" picks "Network lightkey")."""
    chosen, name = chosen.strip().lower(), name.strip().lower()
    return bool(chosen) and (chosen == name or chosen in name)


def chosen_ports(chosen, ports):
    """The (handle, name) ports a chosen name picks: those with exactly that name when there are any,
    otherwise those whose name holds it. "Tracks" picks "Tracks", not also "Tracks Backup"."""
    exact = [p for p in ports if chosen.strip().lower() == p[1].strip().lower()]
    return exact or [p for p in ports if matches(chosen, p[1])]


class CoreMidi:
    def __init__(self, name="SHOWTIME"):
        self.cm = ctypes.cdll.LoadLibrary(COREMIDI)
        self.cf = ctypes.cdll.LoadLibrary(COREFOUNDATION)
        cm, cf = self.cm, self.cf
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cm.MIDIClientCreate.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        cm.MIDIOutputPortCreate.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        cm.MIDIInputPortCreate.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ReadProc, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        cm.MIDIGetNumberOfDestinations.restype = ctypes.c_ulong
        cm.MIDIGetNumberOfSources.restype = ctypes.c_ulong
        cm.MIDIGetDestination.restype = ctypes.c_uint32
        cm.MIDIGetDestination.argtypes = [ctypes.c_ulong]
        cm.MIDIGetSource.restype = ctypes.c_uint32
        cm.MIDIGetSource.argtypes = [ctypes.c_ulong]
        cm.MIDIObjectGetStringProperty.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        cm.MIDIPortConnectSource.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        cm.MIDIPortDisconnectSource.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cm.MIDIPacketListInit.restype = ctypes.c_void_p
        cm.MIDIPacketListInit.argtypes = [ctypes.c_void_p]
        cm.MIDIPacketListAdd.restype = ctypes.c_void_p
        cm.MIDIPacketListAdd.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_ulong, ctypes.c_char_p]
        cm.MIDISend.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        self.display_name = ctypes.c_void_p.in_dll(cm, "kMIDIPropertyDisplayName")
        self.lock = threading.Lock()
        self.client, self.out_port, self.in_port = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
        self._check(cm.MIDIClientCreate(self._cf(name), None, None, ctypes.byref(self.client)), "create a MIDI client")
        self._check(cm.MIDIOutputPortCreate(self.client, self._cf(name + " out"), ctypes.byref(self.out_port)), "open a MIDI output")
        self._reader = ReadProc(self._read)   # kept, so the callback is not freed while CoreMIDI holds it
        self._check(cm.MIDIInputPortCreate(self.client, self._cf(name + " in"), self._reader, None, ctypes.byref(self.in_port)),
                    "open a MIDI input")
        self.heard = None          # called with (status, data1, data2) for each message heard
        self.chosen_input = ""
        self.connected = {}        # endpoint -> name, for the chosen input
        self.error = None
        self.arm = platform.machine().lower() in ("arm64", "aarch64")
        threading.Thread(target=self._keep_connected, daemon=True).start()

    def run_loop(self):
        """Turn this thread's run loop for as long as the process runs, so CoreMIDI can say when ports change."""
        self.cf.CFRunLoopRunInMode.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_bool]
        mode = ctypes.c_void_p.in_dll(self.cf, "kCFRunLoopDefaultMode")
        while True:
            self.cf.CFRunLoopRunInMode(mode, 1.0, False)

    def _check(self, status, what):
        if status != 0:
            raise OSError(f"CoreMIDI could not {what} (error {status}).")

    def _cf(self, text):
        return self.cf.CFStringCreateWithCString(None, text.encode("utf-8"), UTF8)

    def _name(self, endpoint):
        value = ctypes.c_void_p()
        if self.cm.MIDIObjectGetStringProperty(endpoint, self.display_name, ctypes.byref(value)) != 0 or not value:
            return ""
        buffer = ctypes.create_string_buffer(512)
        ok = self.cf.CFStringGetCString(value, buffer, 512, UTF8)
        self.cf.CFRelease(value)
        return buffer.value.decode("utf-8", "replace") if ok else ""

    def _destinations(self):
        return [(d, self._name(d)) for d in (self.cm.MIDIGetDestination(i) for i in range(self.cm.MIDIGetNumberOfDestinations())) if d]

    def _sources(self):
        return [(s, self._name(s)) for s in (self.cm.MIDIGetSource(i) for i in range(self.cm.MIDIGetNumberOfSources())) if s]

    def outputs(self):
        return [name for _, name in self._destinations()]

    def inputs(self):
        return [name for _, name in self._sources()]

    def problem(self):
        return self.error

    def send(self, chosen, channel, note, velocity):
        if not chosen:
            raise OSError("Choose a MIDI output in the presenter's settings.")
        targets = [d for d, _ in chosen_ports(chosen, self._destinations())]
        if not targets:
            raise OSError(f'The MIDI output "{chosen}" is not there. Check the network session in Audio MIDI Setup.')
        status = 0x90 | ((channel - 1) & 0x0F)
        self._send(targets[0], bytes([status, note & 0x7F, velocity & 0x7F]))
        threading.Timer(NOTE_OFF_AFTER, lambda: self._quiet(targets[0], bytes([0x80 | ((channel - 1) & 0x0F), note & 0x7F, 0]))).start()

    def _quiet(self, target, message):
        try:
            self._send(target, message)
        except OSError:
            pass

    def _send(self, target, message):
        buffer = ctypes.create_string_buffer(1024)
        with self.lock:
            packet = self.cm.MIDIPacketListInit(buffer)
            packet = self.cm.MIDIPacketListAdd(buffer, 1024, packet, 0, len(message), message)
            if not packet:
                raise OSError("The MIDI message could not be made.")
            self._check(self.cm.MIDISend(self.out_port, target, buffer), "send MIDI")

    def listen(self, heard):
        self.heard = heard

    def choose_input(self, name):
        with self.lock:
            self.chosen_input = name or ""
            for endpoint in list(self.connected):
                self.cm.MIDIPortDisconnectSource(self.in_port, endpoint)
            self.connected = {}
        self._connect()

    def _connect(self):
        if not self.chosen_input:
            return
        with self.lock:
            for endpoint, name in chosen_ports(self.chosen_input, self._sources()):
                if endpoint not in self.connected:
                    if self.cm.MIDIPortConnectSource(self.in_port, endpoint, None) == 0:
                        self.connected[endpoint] = name

    def _keep_connected(self):
        while True:
            time.sleep(RECONNECT_EVERY)
            try:
                self._connect()
                self.error = None
            except Exception as error:   # keep looking; say why on the page
                self.error = f"MIDI in: {error}"

    def _read(self, packets, _ref, _source):
        """CoreMIDI calls this on its own thread with a MIDIPacketList. Its packets are packed with
        4-byte alignment on Apple silicon and none on Intel (MIDIPacketNext in MIDIServices.h)."""
        try:
            count = ctypes.c_uint32.from_address(packets).value
            at = packets + 4
            for _ in range(min(count, 256)):
                length = ctypes.c_uint16.from_address(at + 8).value
                data = ctypes.string_at(at + 10, length)
                for message in split_messages(data):
                    if self.heard is not None:
                        self.heard(*message)
                end = at + 10 + length
                at = (end + 3) & ~3 if self.arm else end
        except Exception:
            pass   # a bad packet is dropped; the presenter carries on


SYSTEM_DATA = {0xF1: 1, 0xF2: 2, 0xF3: 1}   # MTC quarter frame, song position, song select


def split_messages(data):
    """(status, data1, data2) for each channel message in a run of MIDI bytes. Running status is
    followed; system messages and their data bytes are skipped."""
    # real-time bytes (clock, start, stop) can sit anywhere, even inside a message, and change nothing
    data = bytes(b for b in data if b < 0xF8)
    out, status, i = [], None, 0
    while i < len(data):
        byte = data[i]
        if byte >= 0xF0:
            # a system message ends running status, and its data bytes are not notes
            status = None
            i += 1
            if byte == 0xF0:
                while i < len(data) and data[i] != 0xF7:
                    i += 1
                i += 1
            else:
                i += SYSTEM_DATA.get(byte, 0)
            continue
        if byte & 0x80:
            status = byte
            i += 1
        if status is None:
            i += 1
            continue
        size = 1 if status & 0xF0 in (0xC0, 0xD0) else 2
        body = data[i:i + size]
        if len(body) < size:
            break
        out.append((status, body[0], body[1] if size == 2 else 0))
        i += size
    return out


def open_midi():
    """The CoreMIDI connection, or None where there is no CoreMIDI.

    CoreMIDI tells a client about ports that appear later (another app's virtual source, such as
    SHOWTIME Tracks, or a network session) only through the run loop of the thread that made the
    client. The spine's threads have no run loop, so the client is made on a thread of its own that
    keeps one turning. Without it a port that comes up after the spine is never listed."""
    made, ready = {}, threading.Event()

    def run():
        try:
            made["midi"] = CoreMidi()
        except (OSError, AttributeError, ValueError):
            made["midi"] = None
        ready.set()
        if made["midi"] is not None:
            made["midi"].run_loop()

    threading.Thread(target=run, name="coremidi", daemon=True).start()
    ready.wait(10)
    return made.get("midi")
