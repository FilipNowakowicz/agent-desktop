"""Minimal Wayland client for session-local pointer input (no Python dependencies).

Speaks just enough of the wire protocol to bind wl_output and
zwlr_virtual_pointer_manager_v1 on one private compositor socket.
"""

import array
import ctypes
import ctypes.util
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}
VERTICAL, HORIZONTAL = 0, 1
SOURCE_WHEEL = 0


class WaylandError(RuntimeError):
    pass


def fixed(value):
    return int(round(value * 256))


def string(value):
    data = value.encode() + b"\0"
    return struct.pack("=I", len(data)) + data + b"\0" * (-len(data) % 4)


# Typed keys are paced like fast typing (xdotool waits 12 ms). Sent as one burst,
# LibreOffice handled navigation keys after all the text sent with them, so
# rows typed with Tab, Home and Down landed in the wrong cells (F006).
KEY_INTERVAL = float(os.environ.get("AGENT_DESKTOP_KEY_INTERVAL_MS", 8)) / 1000


def timestamp():
    return int(time.monotonic() * 1000) & 0xFFFFFFFF


class Connection:
    def __init__(self, path, timeout=5):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.settimeout(timeout)
        self.socket.connect(str(path))
        self.buffer = b""
        self.next_id = 2  # 1 is wl_display
        self.globals = {}
        self.outputs = {}
        self.listeners = {}
        self.registry = self.new_id()
        self.send(1, 1, struct.pack("=I", self.registry))  # wl_display.get_registry
        self.listeners[self.registry] = self.registry_event
        self.roundtrip()

    def close(self):
        self.socket.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def new_id(self):
        value = self.next_id
        self.next_id += 1
        return value

    def send(self, obj, opcode, payload=b"", fd=None):
        size = 8 + len(payload)
        message = struct.pack("=II", obj, size << 16 | opcode) + payload
        if fd is None:
            self.socket.sendall(message)
            return
        rights = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [fd]))]
        sent = self.socket.sendmsg([message], rights)
        if sent < len(message):
            self.socket.sendall(message[sent:])

    def bind(self, interface, version):
        if interface not in self.globals:
            raise WaylandError(f"Compositor does not provide {interface}")
        name, advertised = self.globals[interface][0]
        new = self.new_id()
        self.send(
            self.registry,
            0,
            struct.pack("=I", name)
            + string(interface)
            + struct.pack("=II", min(version, advertised), new),
        )
        return new

    def registry_event(self, opcode, payload):
        if opcode == 0:  # global(name, interface, version)
            name, length = struct.unpack_from("=II", payload)
            interface = payload[8 : 8 + length - 1].decode()
            offset = 8 + length + (-length % 4)
            (version,) = struct.unpack_from("=I", payload, offset)
            self.globals.setdefault(interface, []).append((name, version))

    def roundtrip(self):
        callback = self.new_id()
        done = []
        self.listeners[callback] = lambda _opcode, _payload: done.append(True)
        self.send(1, 0, struct.pack("=I", callback))  # wl_display.sync
        while not done:
            self.dispatch()
        del self.listeners[callback]

    def dispatch(self):
        while len(self.buffer) < 8:
            self.receive()
        obj, word = struct.unpack_from("=II", self.buffer)
        size, opcode = word >> 16, word & 0xFFFF
        while len(self.buffer) < size:
            self.receive()
        payload, self.buffer = self.buffer[8:size], self.buffer[size:]
        if obj == 1 and opcode == 0:  # wl_display.error(object, code, message)
            _, code, length = struct.unpack_from("=III", payload)
            message = payload[12 : 12 + length - 1].decode(errors="replace")
            raise WaylandError(f"Wayland protocol error {code}: {message}")
        listener = self.listeners.get(obj)
        if listener:
            listener(opcode, payload)

    def receive(self):
        data = self.socket.recv(65536)
        if not data:
            raise WaylandError("Compositor closed the connection")
        self.buffer += data

    def watch_output(self):
        """Bind the single output; its mode and scale stay current in the result."""
        outputs = self.globals.get("wl_output", [])
        if len(outputs) != 1:
            raise WaylandError(f"Expected one output, found {len(outputs)}")
        state = {"scale": 1}

        def event(opcode, payload):
            if opcode == 1:  # mode(flags, width, height, refresh)
                flags, width, height, _ = struct.unpack_from("=Iiii", payload)
                if flags & 1:  # current
                    state["width"], state["height"] = width, height
            elif opcode == 3:  # scale(factor)
                (state["scale"],) = struct.unpack_from("=i", payload)

        output = self.bind("wl_output", 2)
        self.listeners[output] = event
        self.roundtrip()
        if "width" not in state:
            raise WaylandError("Output reported no current mode")
        return state


class VirtualPointer:
    """A persistent virtual pointer on a private compositor socket.

    Keep one per session: destroying the seat's only pointer device removes the
    pointer capability, and clients may miss input until they rebind.
    """

    moved = False  # whether move() was ever called

    def __init__(self, display_path):
        self.connection = Connection(display_path)
        self.output = self.connection.watch_output()
        manager = self.connection.bind("zwlr_virtual_pointer_manager_v1", 1)
        self.id = self.connection.new_id()
        self.connection.send(manager, 0, struct.pack("=II", 0, self.id))
        self.connection.roundtrip()

    @property
    def size(self):
        return self.output["width"], self.output["height"]

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def request(self, opcode, fmt="", *values):
        self.connection.send(self.id, opcode, struct.pack("=" + fmt, *values))

    def check(self, x, y):
        # Process pending output events first so mode/scale changes apply.
        self.connection.roundtrip()
        if self.output["scale"] != 1:
            raise ValueError("Only output scale 1 is supported")
        width, height = self.size
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError("Coordinates outside private desktop")

    def move(self, x, y):
        self.moved = True
        width, height = self.size
        self.request(1, "IIIII", timestamp(), int(x), int(y), width, height)
        self.request(4)

    def button(self, name, pressed):
        self.request(2, "III", timestamp(), BUTTONS[name], int(pressed))
        self.request(4)

    def scroll(self, dy, dx):
        """Scroll by mouse-wheel notches (positive dy: down, positive dx: right)."""
        for axis, notches in ((HORIZONTAL, dx), (VERTICAL, dy)):
            if notches:
                self.request(5, "I", SOURCE_WHEEL)
                # axis_discrete: 15 units per notch, as a physical wheel reports.
                self.request(
                    7, "IIii", timestamp(), axis, fixed(15 * notches), int(notches)
                )
        self.request(4)

    def sync(self):
        """Wait until the compositor has processed every request sent so far."""
        self.connection.roundtrip()


MODIFIERS = {"shift": 1, "ctrl": 4, "alt": 8, "logo": 64}
CONTROL_KEYSYMS = {"\n": 0xFF0D, "\t": 0xFF09, "\b": 0xFF08, "\x1b": 0xFF1B}
SHIFT = MODIFIERS["shift"]
# Physical keys pressed for a chord, and the mask each key contributes while held.
MODIFIER_CODES = {"shift": 42, "ctrl": 29, "alt": 56, "logo": 125}
MODIFIER_BITS = {29: 4, 97: 4, 42: 1, 54: 1, 56: 8, 100: 8, 125: 64}

# A US keyboard layout on real evdev codes. Applications such as Chromium also
# interpret physical codes (e.g. 14 is Backspace), so characters must not land
# on codes that mean something else.
US_ROWS = {
    2: "1!",
    3: "2@",
    4: "3#",
    5: "4$",
    6: "5%",
    7: "6^",
    8: "7&",
    9: "8*",
    10: "9(",
    11: "0)",
    12: "-_",
    13: "=+",
    16: "qQ",
    17: "wW",
    18: "eE",
    19: "rR",
    20: "tT",
    21: "yY",
    22: "uU",
    23: "iI",
    24: "oO",
    25: "pP",
    26: "[{",
    27: "]}",
    30: "aA",
    31: "sS",
    32: "dD",
    33: "fF",
    34: "gG",
    35: "hH",
    36: "jJ",
    37: "kK",
    38: "lL",
    39: ";:",
    40: "'\"",
    41: "`~",
    43: "\\|",
    44: "zZ",
    45: "xX",
    46: "cC",
    47: "vV",
    48: "bB",
    49: "nN",
    50: "mM",
    51: ",<",
    52: ".>",
    53: "/?",
    57: "  ",
}
# Function and modifier keys on their physical codes: keysym -> code.
NAMED_KEYS = {
    0xFF1B: 1,
    0xFF08: 14,
    0xFF09: 15,
    0xFF0D: 28,
    0xFFE3: 29,
    0xFFE1: 42,
    0xFFE9: 56,
    0xFFE5: 58,
    0xFF7F: 69,
    0xFF8D: 96,
    0xFF61: 99,
    0xFF50: 102,
    0xFF52: 103,
    0xFF55: 104,
    0xFF51: 105,
    0xFF53: 106,
    0xFF57: 107,
    0xFF54: 108,
    0xFF56: 109,
    0xFF63: 110,
    0xFFFF: 111,
    0xFFEB: 125,
    0xFF67: 127,
    0xFFE4: 97,
    0xFFE2: 54,
    0xFFEA: 100,
    **{0xFFBE + i: 59 + i for i in range(10)},  # F1-F10
    0xFFC8: 87,
    0xFFC9: 88,  # F11, F12
}
# Xwayland rejects a keymap without virtual-modifier mappings.
MODIFIER_MAP = {"Shift": 42, "Control": 29, "Mod1": 56, "Mod2": 69, "Mod4": 125}
# Codes no US layout uses but that applications still accept (102nd key, Ro,
# keypad =/,, Yen, keypad parentheses, F13-F24) carry every other keysym,
# remapped on demand. Chromium drops events from codes without a defined key
# (e.g. 84, 195), so those are excluded.
POOL = (86, 89, 117, 121, 124, 179, 180, *range(183, 195))
FIXED = {}
for _code, _pair in US_ROWS.items():
    for _level, _char in enumerate(_pair):
        FIXED.setdefault(ord(_char), (_code, _level))
FIXED.update({keysym: (code, 0) for keysym, code in NAMED_KEYS.items()})
NAMED_MODIFIERS = {k for k, code in NAMED_KEYS.items() if code in MODIFIER_BITS}


def char_keysym(character):
    """Keysym for one character, matching xkbcommon's Unicode fallback rules."""
    if character in CONTROL_KEYSYMS:
        return CONTROL_KEYSYMS[character]
    point = ord(character)
    if point < 0x20 or 0x7F <= point < 0xA0 or 0xD800 <= point < 0xE000:
        raise ValueError(f"Cannot type control character U+{point:04X}")
    return point if point < 0x100 else 0x1000000 | point


def find_xkbcommon():
    """Any libxkbcommon: keysym names resolve the same in every copy."""
    found = ctypes.util.find_library("xkbcommon")
    if found:
        return found
    for program in ("labwc", "foot", "wayvnc"):
        executable = shutil.which(program)
        if not executable:
            continue
        try:
            linked = subprocess.run(
                ["ldd", executable], capture_output=True, text=True, timeout=5
            ).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for line in linked.splitlines():
            parts = line.split()
            if parts and parts[0].startswith("libxkbcommon.so") and len(parts) > 2:
                return parts[2]
    return None


INVALID_KEY = "Invalid key name"
INVALID_MODIFIER = "Modifiers must be ctrl, alt, shift or logo"


def invalid_key(name):
    """The refusal of a key name. It never repeats the name, which may be a
    password sent as a key by mistake: errors are kept in traces and job records."""
    text = isinstance(name, str) and name
    size = f" ({len(name)} characters, not repeated here)" if text else ""
    return ValueError(
        f"{INVALID_KEY}{size}: use one XKB keysym, spelled exactly, such as Return, "
        "Tab, Escape, BackSpace, Page_Down or t, with modifiers (ctrl, alt, shift, "
        'logo) or chord syntax such as "ctrl+t". To enter text, use type instead'
    )


class Keysyms:
    """Resolve keysym names with the libxkbcommon already loaded by the compositor."""

    def __init__(self, compositor_pid):
        library = None
        try:
            for line in Path(f"/proc/{compositor_pid}/maps").read_text().splitlines():
                path = line.split()[-1]
                if "/libxkbcommon.so" in path:
                    library = path
                    break
        except OSError:
            pass  # e.g. a compositor with capabilities is not dumpable
        library = library or find_xkbcommon()
        if not library:
            raise WaylandError("Cannot locate libxkbcommon")
        self.library = ctypes.CDLL(library)
        self.library.xkb_keysym_from_name.restype = ctypes.c_uint32
        self.library.xkb_keysym_from_name.argtypes = [ctypes.c_char_p, ctypes.c_int]

    def resolve(self, name):
        keysym = self.library.xkb_keysym_from_name(name.encode(), 0)
        if not keysym:
            raise invalid_key(name)
        return keysym

    def known(self, name):
        return bool(self.library.xkb_keysym_from_name(name.encode(), 0))


ISO_LEVEL3_SHIFT = 0xFE03
XKB_KEY_DOWN = 1


class XkbRuleNames(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_char_p)
        for name in ("rules", "model", "layout", "variant", "options")
    ]


class BindLayout:
    """Which physical key produces each keysym under a configured layout.

    Hyprland matches shortcuts by reading a key's code through its configured
    layout, ignoring the sending keyboard's keymap. A chord for "l" must therefore
    use the code that means "l" there (on Dvorak, not the US position).

    With `typing` (text for a nested compositor, which reads the codes of every
    key through its own layout), characters on the AltGr levels are placed as
    well, on the key that gives them while the layout's ISO_Level3_Shift key is
    held, and characters are also placed by their Unicode keysyms.
    """

    def __init__(self, library, typing=False, **names):
        library.xkb_context_new.restype = ctypes.c_void_p
        library.xkb_context_new.argtypes = [ctypes.c_int]
        library.xkb_context_unref.argtypes = [ctypes.c_void_p]
        library.xkb_keymap_new_from_names.restype = ctypes.c_void_p
        library.xkb_keymap_new_from_names.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(XkbRuleNames),
            ctypes.c_int,
        ]
        library.xkb_keymap_unref.argtypes = [ctypes.c_void_p]
        for function in ("xkb_keymap_min_keycode", "xkb_keymap_max_keycode"):
            getattr(library, function).restype = ctypes.c_uint32
            getattr(library, function).argtypes = [ctypes.c_void_p]
        library.xkb_keysym_to_utf32.restype = ctypes.c_uint32
        library.xkb_keysym_to_utf32.argtypes = [ctypes.c_uint32]
        library.xkb_state_new.restype = ctypes.c_void_p
        library.xkb_state_new.argtypes = [ctypes.c_void_p]
        library.xkb_state_unref.argtypes = [ctypes.c_void_p]
        library.xkb_state_update_key.restype = ctypes.c_int
        library.xkb_state_update_key.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_int,
        ]
        library.xkb_state_key_get_one_sym.restype = ctypes.c_uint32
        library.xkb_state_key_get_one_sym.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        library.xkb_keymap_key_get_syms_by_level.restype = ctypes.c_int
        library.xkb_keymap_key_get_syms_by_level.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.POINTER(ctypes.c_uint32)),
        ]
        rules = XkbRuleNames(
            **{key: value.encode() for key, value in names.items() if value}
        )
        context = library.xkb_context_new(0)
        if not context:
            raise WaylandError("Cannot create an xkb context")
        try:
            keymap = library.xkb_keymap_new_from_names(context, ctypes.byref(rules), 0)
            if not keymap:
                raise WaylandError(f"Cannot compile the keyboard layout: {names}")
            try:
                self.rows, self.places = self.read(library, keymap)
                self.level3 = None
                if typing:
                    self.level3 = self.read_third_level(
                        library, keymap, self.rows, self.places
                    )
                    self.alias_characters(library, self.places)
            finally:
                library.xkb_keymap_unref(keymap)
        finally:
            library.xkb_context_unref(context)

    @staticmethod
    def read(library, keymap):
        rows = {}
        places = {}
        first = library.xkb_keymap_min_keycode(keymap)
        last = library.xkb_keymap_max_keycode(keymap)
        for level in (0, 1):
            for xkb_code in range(first, last + 1):
                symbols = ctypes.POINTER(ctypes.c_uint32)()
                count = library.xkb_keymap_key_get_syms_by_level(
                    keymap, xkb_code, 0, level, ctypes.byref(symbols)
                )
                code = xkb_code - 8
                if count != 1 or code <= 0:
                    continue
                keysym = symbols[0]
                row = rows.setdefault(code, [])
                if level == len(row) and keysym not in row:
                    row.append(keysym)
                places.setdefault(keysym, (code, level == 1))
        return rows, places

    @staticmethod
    def read_third_level(library, keymap, rows, places):
        """Add what each key gives while the level-3 key is held, alone and
        with Shift, as (code, shifted, level-3 code). Returns that level-3 code,
        or None if the layout has no ISO_Level3_Shift key."""
        selectors = [c for c, row in rows.items() if row[:1] == [ISO_LEVEL3_SHIFT]]
        if not selectors:
            return None
        # Right Alt where the layout puts AltGr there, as most do.
        level3 = 100 if 100 in selectors else min(selectors)
        shift = MODIFIER_CODES["shift"]
        first = library.xkb_keymap_min_keycode(keymap)
        last = library.xkb_keymap_max_keycode(keymap)
        for shifted in (False, True):
            # The keymap's own state machine, as the nested compositor runs it.
            state = library.xkb_state_new(keymap)
            if not state:
                raise WaylandError("Cannot create an xkb state")
            try:
                if shifted:
                    library.xkb_state_update_key(state, shift + 8, XKB_KEY_DOWN)
                library.xkb_state_update_key(state, level3 + 8, XKB_KEY_DOWN)
                for xkb_code in range(first, last + 1):
                    code = xkb_code - 8
                    if code <= 0 or code in (level3, shift):
                        continue
                    keysym = library.xkb_state_key_get_one_sym(state, xkb_code)
                    known = places.get(keysym)
                    # Replaces only a key past X11's 255 (EuroSign on evdev's 435).
                    if keysym and (not known or known[0] + 8 > 255 and code < 248):
                        places[keysym] = (code, shifted, level3)
            finally:
                library.xkb_state_unref(state)
        return level3

    @staticmethod
    def alias_characters(library, places):
        """Typed text arrives as Unicode keysyms (U+20AC for the euro sign);
        layouts name most of them (EuroSign, aogonek). Place both."""
        for keysym, place in list(places.items()):
            point = library.xkb_keysym_to_utf32(keysym)
            if not point or point >= 0x110000:
                continue
            try:
                places.setdefault(char_keysym(chr(point)), place)
            except ValueError:
                continue  # control characters

    def place(self, keysym):
        """(code, shifted, keysyms of that key, level-3 code or None), or None
        if no key produces it. A level-3 code must be held around the key."""
        if keysym not in self.places:
            return None
        code, shifted, *level3 = self.places[keysym]
        return code, shifted, self.rows.get(code, []), (level3 or [None])[0]


class VirtualKeyboard:
    """A persistent virtual keyboard with a US layout plus on-demand extra keys.

    Keymap uploads and key events share one ordered connection, so a client
    always receives the keymap before the keys that need it.
    """

    def __init__(self, display_path, scratch_directory):
        self.connection = Connection(display_path)
        self.scratch = scratch_directory
        seat = self.connection.bind("wl_seat", 1)
        manager = self.connection.bind("zwp_virtual_keyboard_manager_v1", 1)
        self.id = self.connection.new_id()
        self.connection.send(manager, 0, struct.pack("=II", seat, self.id))
        self.extra = {}  # pool code -> keysym
        self.recent = list(POOL)  # least recently used first
        self.pinned = set()  # pool codes needed by keys not yet sent
        self.overrides = {}  # code -> keysyms, for the key being sent
        self.held = {}  # code -> keysyms it was given while held, or None
        self.mask = 0  # modifiers from held keys
        self.uploaded = None
        self.dirty = True
        self.upload()
        self.connection.roundtrip()

    def close(self):
        self.connection.close()

    def keymap(self):
        symbols = {}
        for code, pair in US_ROWS.items():
            symbols[code] = [ord(pair[0]), ord(pair[1])]
        for keysym, code in NAMED_KEYS.items():
            symbols[code] = [keysym]
        for code, keysym in self.extra.items():
            symbols[code] = [keysym]
        symbols.update({c: row for c, row in self.held.items() if row})
        symbols.update(self.overrides)
        codes = sorted(symbols)
        lines = [
            "xkb_keymap {",
            'xkb_keycodes "(unnamed)" {',
            f"minimum = 8; maximum = {max(codes) + 8};",
            *(f"<K{c}> = {c + 8};" for c in codes),
            "};",
            'xkb_types "(unnamed)" { include "complete" };',
            'xkb_compatibility "(unnamed)" { include "complete" };',
            'xkb_symbols "(unnamed)" {',
            *(
                f"key <K{c}> {{[{', '.join(f'0x{k:x}' for k in symbols[c])}]}};"
                for c in codes
            ),
            *(f"modifier_map {m} {{ <K{c}> }};" for m, c in MODIFIER_MAP.items()),
            "};",
            "};",
        ]
        return ("\n".join(lines) + "\n").encode() + b"\0"

    def upload(self):
        data = self.keymap()
        self.dirty = False
        if data == self.uploaded:
            return
        self.uploaded = data
        with tempfile.TemporaryFile(dir=self.scratch) as stream:
            stream.write(data)
            stream.flush()
            # zwp_virtual_keyboard_v1.keymap(format=xkb_v1, fd, size)
            self.connection.send(
                self.id, 0, struct.pack("=II", 1, len(data)), fd=stream.fileno()
            )
            self.connection.roundtrip()

    def lookup(self, keysym):
        """(code, shifted) for a keysym, or None if the extra pool is exhausted."""
        if keysym in FIXED:
            return FIXED[keysym][0], FIXED[keysym][1] == 1
        code = next((c for c, k in self.extra.items() if k == keysym), None)
        if code is None:
            free = [c for c in self.recent if c not in self.pinned]
            if not free:
                return None
            code = free[0]
            self.extra[code] = keysym
            self.dirty = True
        self.recent.remove(code)
        self.recent.append(code)
        self.pinned.add(code)
        return code, False

    def send(self, keys, repeat=1):
        if self.dirty:
            self.upload()
        # A real Shift around shifted keys, held through a run of them: a viewer
        # that forwards key codes to a virtual machine never sees a mask alone.
        pressed = False
        for code, shifted in keys:
            shifted = shifted and not self.mask & SHIFT
            if shifted != pressed:
                self.event(MODIFIER_CODES["shift"], int(shifted))
                self.modifiers(self.mask | (SHIFT if shifted else 0))
                pressed = shifted
            for _ in range(repeat):
                self.tap(code)
        if pressed:
            self.event(MODIFIER_CODES["shift"], 0)
            self.modifiers(self.mask)
        self.pinned = {code for code in self.held if code in POOL}

    def tap(self, code):
        self.connection.send(self.id, 1, struct.pack("=III", timestamp(), code, 1))
        self.connection.send(self.id, 1, struct.pack("=III", timestamp(), code, 0))
        self.connection.roundtrip()
        time.sleep(KEY_INTERVAL)

    def modifiers(self, mask):
        self.connection.send(self.id, 2, struct.pack("=IIII", mask, 0, 0, 0))

    def type(self, text, layout=None):
        """Type text. A compositor nested in this one translates key codes
        through its own layout, so with `layout` each character goes to the code
        that layout reads as it, with a real Shift and level-3 (AltGr) press
        where it needs them (a modifier mask alone is not seen by the nested
        compositor). Returns how many characters had no key in that layout.
        """
        pending = []
        missing = 0
        for keysym in [char_keysym(c) for c in text]:
            placed = layout.place(keysym) if layout else None
            if layout and not placed:
                missing += 1
            if placed:
                self.send(pending)
                pending = []
                code, shifted, _, level3 = placed
                shifted = shifted and not self.mask & SHIFT
                level3 = level3 not in self.held and level3
                if shifted:
                    self.event(MODIFIER_CODES["shift"], 1)
                if level3:
                    self.event(level3, 1)
                self.send([(code, False)])
                if level3:
                    self.event(level3, 0)
                if shifted:
                    self.event(MODIFIER_CODES["shift"], 0)
                continue
            key = self.lookup(keysym)
            if key is None:
                # Every extra key is in use by pending keys: send them first.
                self.send(pending)
                pending = []
                key = self.lookup(keysym)
            pending.append(key)
        self.send(pending)
        self.connection.roundtrip()
        return missing

    def key(self, keysym, modifiers=(), repeat=1, layout=None):
        """Press real modifier keys around a key, as a physical keyboard would.

        Release shortcuts fire on the modifier's own release event, which a
        modifier mask alone never produces. `layout` places the key where a
        compositor resolving shortcuts through it expects to find it.
        """
        placed = layout.place(keysym) if layout else None
        level3 = None
        if placed:
            code, shifted, row, level3 = placed
            level3 = level3 not in self.held and level3
            self.overrides = {code: row}
            self.dirty = True
            # A real Shift press: a compositor resolving through a layout of
            # its own (a nested one) never sees a modifier mask. Not while a
            # Shift is held (key_down): releasing ours would clear its mask.
            if shifted and "shift" not in modifiers and not self.mask & SHIFT:
                modifiers = [*modifiers, "shift"]
            key = code, False
        else:
            key = self.lookup(keysym)
        if self.dirty:
            self.upload()
        pressed = []
        for name in modifiers:
            code = MODIFIER_CODES[name]
            if code not in self.held and code not in pressed:
                self.event(code, 1)
                pressed.append(code)
                self.mask |= MODIFIER_BITS[code]
                self.modifiers(self.mask)
        if level3:
            self.event(level3, 1)
        self.send([key], repeat)
        if level3:
            self.event(level3, 0)
        for code in reversed(pressed):
            self.event(code, 0)
            self.mask &= ~MODIFIER_BITS[code]
            self.modifiers(self.mask)
        if self.overrides:
            self.overrides = {}
            self.dirty = True
        self.connection.roundtrip()

    def event(self, code, state):
        self.connection.send(self.id, 1, struct.pack("=III", timestamp(), code, state))

    def down(self, keysym, layout=None):
        """Press a key and leave it held until up() or release_all()."""
        placed = None if keysym in NAMED_MODIFIERS else layout and layout.place(keysym)
        if placed and placed[3]:
            raise ValueError(
                "That character needs AltGr in the nested Hyprland's layout and "
                "cannot be held; use key or type"
            )
        if placed:
            code, _, row, _ = placed
        else:
            found = self.lookup(keysym)
            if found is None:
                raise ValueError("Too many keys are held")
            code, row = found[0], None
        if code in self.held:
            raise ValueError("That key is already held")
        self.held[code] = row
        self.dirty = self.dirty or bool(row)
        if self.dirty:
            self.upload()
        self.event(code, 1)
        if code in MODIFIER_BITS:
            self.mask |= MODIFIER_BITS[code]
            self.modifiers(self.mask)
        self.connection.roundtrip()

    def up(self, keysym, layout=None):
        placed = None if keysym in NAMED_MODIFIERS else layout and layout.place(keysym)
        # The layout can differ from the one at down(), e.g. after a focus change.
        codes = [placed[0]] if placed else []
        codes += FIXED.get(keysym, ())[:1]
        codes += [c for c, k in self.extra.items() if k == keysym]
        code = next((c for c in codes if c in self.held), None)
        if code is None:
            raise ValueError("That key is not held")
        self.lift(code)
        self.connection.roundtrip()

    def lift(self, code):
        self.event(code, 0)
        row = self.held.pop(code)
        self.pinned.discard(code)
        if code in MODIFIER_BITS and not any(
            MODIFIER_BITS.get(other) == MODIFIER_BITS[code] for other in self.held
        ):
            self.mask &= ~MODIFIER_BITS[code]
            self.modifiers(self.mask)
        self.dirty = self.dirty or bool(row)

    def release_all(self):
        """Release every held key, modifiers last."""
        for code in sorted(self.held, key=lambda c: c in MODIFIER_BITS):
            self.lift(code)
        self.connection.roundtrip()


TOPLEVEL_STATES = {0: "maximized", 1: "minimized", 2: "activated", 3: "fullscreen"}


def read_string(payload, offset=0):
    (length,) = struct.unpack_from("=I", payload, offset)
    return payload[offset + 4 : offset + 4 + length - 1].decode(errors="replace")


class Toplevels:
    """Live window list from the wlr foreign-toplevel protocol."""

    def __init__(self, display_path):
        self.connection = Connection(display_path)
        self.seat = self.connection.bind("wl_seat", 1)
        manager = self.connection.bind("zwlr_foreign_toplevel_manager_v1", 3)
        self.connection.listeners[manager] = self.manager_event
        self.windows = {}  # protocol object id -> window record
        self.serial = 0
        self.connection.roundtrip()

    def close(self):
        self.connection.close()

    def manager_event(self, opcode, payload):
        if opcode != 0:  # toplevel(new_id)
            return
        (handle,) = struct.unpack_from("=I", payload)
        self.serial += 1
        window = {
            "id": f"w{self.serial}",
            "title": "",
            "app_id": "",
            "states": [],
            "parent": None,
        }
        pending = dict(window)

        def event(opcode, payload):
            if opcode == 0:
                pending["title"] = read_string(payload)
            elif opcode == 1:
                pending["app_id"] = read_string(payload)
            elif opcode == 4:
                (length,) = struct.unpack_from("=I", payload)
                values = struct.unpack_from(f"={length // 4}I", payload, 4)
                pending["states"] = sorted(
                    TOPLEVEL_STATES[v] for v in values if v in TOPLEVEL_STATES
                )
            elif opcode == 5:  # done: apply the atomic update
                self.windows[handle] = dict(pending)
            elif opcode == 6:  # closed
                self.windows.pop(handle, None)
                self.connection.listeners.pop(handle, None)
                self.connection.send(handle, 7)  # destroy
            elif opcode == 7:
                (parent,) = struct.unpack_from("=I", payload)
                pending["parent"] = parent or None

        self.connection.listeners[handle] = event

    def current(self):
        self.connection.roundtrip()
        by_handle = {h: w["id"] for h, w in self.windows.items()}
        return [
            {**w, "parent": by_handle.get(w["parent"])} for w in self.windows.values()
        ]

    def activate(self, window_id, before_mutation=None):
        self.connection.roundtrip()
        for handle, window in self.windows.items():
            if window["id"] == window_id:
                if before_mutation:
                    before_mutation()
                self.connection.send(handle, 4, struct.pack("=I", self.seat))
                break
        else:
            raise ValueError(
                f"Unknown window: {window_id}. Use an id from desktop_windows (CLI: "
                "windows), which also lists windows on other workspaces"
            )
        # A sync confirms request processing, not that activation was accepted.
        # Observe the compositor's state before allowing the caller to type.
        deadline = time.monotonic() + 2
        while True:
            target = next((w for w in self.current() if w["id"] == window_id), None)
            if target is None:
                raise WaylandError(f"Window closed during activation: {window_id}")
            if "activated" in target["states"]:
                return target
            if time.monotonic() >= deadline:
                raise WaylandError(f"Window activation timed out: {window_id}")
            time.sleep(0.01)

    def close_app(self, app_id):
        """Ask the windows of one application to close; how many were asked."""
        self.connection.roundtrip()
        handles = [h for h, w in self.windows.items() if w["app_id"] == app_id]
        for handle in handles:
            self.connection.send(handle, 5)  # close
        self.connection.roundtrip()
        return len(handles)

    def close_all(self, timeout):
        """Ask every window to close, as a person would; True if all closed."""
        self.connection.roundtrip()
        for handle in list(self.windows):
            self.connection.send(handle, 5)  # close
        deadline = time.monotonic() + timeout
        while self.current():
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        return True


def clear_selection(display_path):
    """Clear the session's clipboard and primary selection through data-control."""
    with Connection(display_path) as connection:
        for interface in (
            "ext_data_control_manager_v1",
            "zwlr_data_control_manager_v1",
        ):
            if interface in connection.globals:
                break
        else:
            raise WaylandError("Compositor provides no data-control protocol")
        version = connection.globals[interface][0][1]
        seat = connection.bind("wl_seat", 1)
        manager = connection.bind(interface, 2)
        device = connection.new_id()
        connection.send(manager, 1, struct.pack("=II", device, seat))
        connection.send(device, 0, struct.pack("=I", 0))  # set_selection(null)
        if version >= 2 or interface.startswith("ext_"):
            connection.send(device, 2, struct.pack("=I", 0))  # set_primary_selection
        connection.roundtrip()


TEXT_TYPES = ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "STRING", "TEXT")


def read_selection(display_path, limit, timeout=5):
    """The session clipboard's text as bytes, through data-control; None if empty.

    Raises WaylandError when the clipboard holds no text, exceeds `limit` bytes,
    or its owner does not answer within `timeout` seconds.
    """
    with Connection(display_path, timeout=timeout) as connection:
        for interface in (
            "ext_data_control_manager_v1",
            "zwlr_data_control_manager_v1",
        ):
            if interface in connection.globals:
                break
        else:
            raise WaylandError("Compositor provides no data-control protocol")
        seat = connection.bind("wl_seat", 1)
        manager = connection.bind(interface, 1)
        device = connection.new_id()
        offers = {}  # offer object -> mime types
        state = {"selection": None, "seen": False}

        def offer_event(offer):
            def event(opcode, payload):
                if opcode == 0:  # offer(mime_type)
                    (length,) = struct.unpack_from("=I", payload)
                    offers[offer].append(payload[4 : 4 + length - 1].decode())

            return event

        def device_event(opcode, payload):
            if opcode == 0:  # data_offer(new_id)
                (offer,) = struct.unpack_from("=I", payload)
                offers[offer] = []
                connection.listeners[offer] = offer_event(offer)
            elif opcode == 1:  # selection(offer or null)
                (offer,) = struct.unpack_from("=I", payload)
                state["selection"] = offer or None
                state["seen"] = True

        connection.listeners[device] = device_event
        connection.send(manager, 1, struct.pack("=II", device, seat))
        connection.roundtrip()
        offer = state["selection"]
        if offer is None:
            return None
        mime = next((m for m in TEXT_TYPES if m in offers.get(offer, [])), None)
        if mime is None:
            raise WaylandError("The clipboard holds no text")
        read, write = os.pipe()
        try:
            connection.send(offer, 0, string(mime), fd=write)  # receive
            os.close(write)
            write = None
            connection.roundtrip()
            data = b""
            deadline = time.monotonic() + timeout
            os.set_blocking(read, False)
            while True:
                try:
                    chunk = os.read(read, 65536)
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise WaylandError(
                            "The clipboard owner did not answer"
                        ) from None
                    time.sleep(0.01)
                    continue
                if not chunk:
                    return data
                data += chunk
                if len(data) > limit:
                    raise WaylandError(f"The clipboard holds more than {limit} bytes")
        finally:
            os.close(read)
            if write is not None:
                os.close(write)


def set_output_size(display_path, width, height, timeout=5):
    """Give the compositor's single output a custom mode, through wlr-output-management."""
    with Connection(display_path, timeout=timeout) as connection:
        manager = connection.bind("zwlr_output_manager_v1", 1)
        heads, state = [], {}

        def manager_event(opcode, payload):
            if opcode == 0:  # head(new_id)
                heads.append(struct.unpack_from("=I", payload)[0])
            elif opcode == 1:  # done(serial)
                state["serial"] = struct.unpack_from("=I", payload)[0]

        connection.listeners[manager] = manager_event
        deadline = time.monotonic() + timeout
        while "serial" not in state:
            if time.monotonic() >= deadline:
                raise WaylandError("Output manager sent no configuration")
            connection.roundtrip()
        if len(heads) != 1:
            raise WaylandError(f"Expected one output, found {len(heads)}")
        configuration = connection.new_id()
        connection.send(manager, 0, struct.pack("=II", configuration, state["serial"]))
        result = {}
        connection.listeners[configuration] = lambda opcode, _payload: result.update(
            outcome=("succeeded", "failed", "cancelled")[opcode]
        )
        head = connection.new_id()
        connection.send(configuration, 0, struct.pack("=II", head, heads[0]))
        connection.send(head, 1, struct.pack("=iii", width, height, 0))
        connection.send(configuration, 2)  # apply
        while "outcome" not in result:
            if time.monotonic() >= deadline:
                raise WaylandError("Output configuration was not answered")
            connection.dispatch()
        if result["outcome"] != "succeeded":
            raise WaylandError(f"Output size {width}x{height} {result['outcome']}")


class InputActivity:
    """Notices input on a compositor's seat through ext-idle-notify.

    A thread blocks on the connection, so each event is timestamped when it
    happens. The seat reports input from every device, including our own
    virtual ones; callers tell them apart by when they last sent input.
    """

    def __init__(self, display_path, idle_ms=1000):
        self.connection = Connection(display_path)
        if "ext_idle_notifier_v1" not in self.connection.globals:
            raise WaylandError("Compositor does not provide ext_idle_notifier_v1")
        version = self.connection.globals["ext_idle_notifier_v1"][0][1]
        seat = self.connection.bind("wl_seat", 1)
        notifier = self.connection.bind("ext_idle_notifier_v1", 2)
        notification = self.connection.new_id()
        # Version 2 can ignore idle inhibitors (e.g. a playing video).
        self.ignores_inhibitors = version >= 2
        opcode = 2 if version >= 2 else 1
        self.connection.send(
            notifier, opcode, struct.pack("=III", notification, idle_ms, seat)
        )
        self.idle = False
        self.resumed_at = []  # monotonic times of idle -> active transitions
        self.idled_at = []  # and of active -> idle, `idle_ms` after the last input
        self.connection.listeners[notification] = self.event
        self.connection.roundtrip()
        self.connection.socket.settimeout(None)
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def event(self, opcode, _payload):
        if opcode == 0:  # idled
            self.idle = True
            self.idled_at = [*self.idled_at[-19:], time.monotonic()]
        elif opcode == 1:  # resumed
            self.idle = False
            self.resumed_at = [*self.resumed_at[-19:], time.monotonic()]

    def run(self):
        try:
            while True:
                self.connection.dispatch()
        except (OSError, WaylandError):
            pass

    def close(self):
        try:
            self.connection.socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.connection.close()


def peer_pid(display_path):
    """The process id of the compositor serving a Wayland socket."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.connect(str(display_path))
        credentials = client.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
        )
    return struct.unpack("3i", credentials)[0]
