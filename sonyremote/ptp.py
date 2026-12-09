"""Just enough PTP over USB (system libusb through ctypes) for Sony's PC Remote protocol."""
import ctypes as C
import struct

VID, PID = 0x054C, 0x094E          # Sony ILCE-6000 in PC Remote
IFACE, EP_OUT, EP_IN = 0, 0x02, 0x81
OK, SESSION_ALREADY_OPEN = 0x2001, 0x201E

_lib = C.CDLL("libusb-1.0.so.0")
_lib.libusb_init.argtypes = [C.POINTER(C.c_void_p)]
_lib.libusb_open_device_with_vid_pid.restype = C.c_void_p
_lib.libusb_open_device_with_vid_pid.argtypes = [C.c_void_p, C.c_uint16, C.c_uint16]
for _name in ("libusb_close", "libusb_reset_device"):
    getattr(_lib, _name).argtypes = [C.c_void_p]
_lib.libusb_claim_interface.argtypes = [C.c_void_p, C.c_int]
_lib.libusb_release_interface.argtypes = [C.c_void_p, C.c_int]
_lib.libusb_bulk_transfer.argtypes = [C.c_void_p, C.c_ubyte, C.POINTER(C.c_ubyte), C.c_int,
                                      C.POINTER(C.c_int), C.c_uint]
_ctx = C.c_void_p()
_lib.libusb_init(C.byref(_ctx))

TYPES = {1: "b", 2: "B", 3: "h", 4: "H", 5: "i", 6: "I", 7: "q", 8: "Q"}


class PTPError(IOError):
    pass


class PTP:
    """Just enough PTP over USB bulk transfers for the Sony PC Remote protocol."""

    def __init__(self):
        self.h = _lib.libusb_open_device_with_vid_pid(_ctx, VID, PID)
        if not self.h:
            raise PTPError("camera not found: is it plugged in, with USB Connection set to PC Remote?")
        if _lib.libusb_claim_interface(self.h, IFACE) != 0:
            _lib.libusb_close(self.h)
            raise PTPError("cannot claim the camera (is another program such as gphoto2 using it?)")
        self.tid = 0
        self.buf = (C.c_ubyte * (1 << 20))()

    def close(self):
        _lib.libusb_release_interface(self.h, IFACE)
        _lib.libusb_close(self.h)

    def reset(self):
        _lib.libusb_reset_device(self.h)

    def _write(self, data):
        buf = (C.c_ubyte * len(data)).from_buffer_copy(data)
        n = C.c_int()
        rc = _lib.libusb_bulk_transfer(self.h, EP_OUT, buf, len(data), C.byref(n), 5000)
        if rc != 0:
            raise PTPError(f"USB write failed ({rc})")

    def _read_chunk(self, timeout):
        n = C.c_int()
        rc = _lib.libusb_bulk_transfer(self.h, EP_IN, self.buf, len(self.buf), C.byref(n), timeout)
        if rc != 0:
            raise PTPError(f"USB read failed ({rc})")
        return bytes(self.buf[:n.value])

    def _read_container(self, timeout):
        data = self._read_chunk(timeout)
        length = struct.unpack_from("<I", data)[0]
        parts, got = [data], len(data)
        while got < length:
            chunk = self._read_chunk(timeout)
            parts.append(chunk)
            got += len(chunk)
        data = b"".join(parts)
        ctype, code = struct.unpack_from("<HH", data, 4)
        return ctype, code, data[12:length]

    def transaction(self, op, params=(), data_out=None, timeout=10000):
        self.tid += 1
        self._write(struct.pack("<IHHI", 12 + 4 * len(params), 1, op, self.tid)
                    + b"".join(struct.pack("<I", p) for p in params))
        if data_out is not None:
            self._write(struct.pack("<IHHI", 12 + len(data_out), 2, op, self.tid) + data_out)
        payload = b""
        while True:
            ctype, code, body = self._read_container(timeout)
            if ctype == 2:
                payload = body
            elif ctype == 3:
                return code, payload


class Reader:
    def __init__(self, data):
        self.d, self.i = data, 0

    def take(self, fmt):
        v = struct.unpack_from("<" + fmt, self.d, self.i)
        self.i += struct.calcsize("<" + fmt)
        return v[0] if len(v) == 1 else v

    def string(self):
        n = self.take("B")
        s = self.d[self.i:self.i + 2 * n].decode("utf-16-le").rstrip("\x00")
        self.i += 2 * n
        return s

    def value(self, dtype):
        if dtype == 0xFFFF:
            return self.string()
        if dtype & 0x4000:
            return [self.take(TYPES[dtype & 0xFF]) for _ in range(self.take("I"))]
        return self.take(TYPES[dtype])


def parse_props(data):
    """Sony SDIO_GetAllExtDevicePropInfo: every setting with its value and choices."""
    r = Reader(data)
    count = r.take("I")
    r.take("I")
    props = {}
    for _ in range(count):
        code, dtype, writable, enabled = r.take("HHBB")
        r.value(dtype)                                  # factory default
        p = {"type": dtype, "writable": bool(writable), "enabled": enabled, "current": r.value(dtype)}
        form = r.take("B")
        if form == 1:
            p["range"] = [r.value(dtype) for _ in range(3)]
        elif form == 2:
            p["choices"] = [r.value(dtype) for _ in range(r.take("H"))]
        props[code] = p
    return props
