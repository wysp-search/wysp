"""A rough town for a visitor's connection, so weather and "near me" work without Settings.

Uses DB-IP's free "IP to City Lite" database (CC BY 4.0, no sign-up), a file on our own
server: the lookup happens in memory on the server and nothing is sent anywhere. The
address is never written down, and only the town name is used, for that one page.

The database is in the open MaxMind DB format (.mmdb). This is a small reader for it,
so no extra package is needed. deploy/setup.sh downloads the file each month.
"""
import ipaddress
import mmap
import os
import struct
import threading
from pathlib import Path

DB_PATH = Path(os.environ.get("GEOIP_DB", Path(__file__).resolve().parent / "data" / "dbip-city-lite.mmdb"))
_META = b"\xab\xcd\xefMaxMind.com"


class Reader:
    def __init__(self, path):
        f = open(path, "rb")
        self.buf = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        f.close()
        start = self.buf.rfind(_META, max(0, len(self.buf) - 128 * 1024))
        if start < 0:
            raise ValueError("not a MaxMind DB file")
        meta_start = start + len(_META)
        self.meta, _ = self._decode(meta_start, meta_start)
        self.nodes = int(self.meta["node_count"])
        self.rsize = int(self.meta["record_size"])
        if self.rsize not in (24, 28, 32):
            raise ValueError("unknown record size")
        self.node_bytes = self.rsize * 2 // 8
        self.tree_size = self.nodes * self.node_bytes
        self.data_start = self.tree_size + 16
        self.v4_start = 0
        if int(self.meta.get("ip_version", 4)) == 6:
            node = 0
            for _ in range(96):
                if node >= self.nodes:
                    break
                node = self._record(node, 0)
            self.v4_start = node

    # ---------------------------------------------------------------- tree
    def _record(self, node, bit):
        b = self.buf
        o = node * self.node_bytes
        if self.rsize == 24:
            o += 3 * bit
            return (b[o] << 16) | (b[o + 1] << 8) | b[o + 2]
        if self.rsize == 28:
            if bit == 0:
                return ((b[o + 3] & 0xF0) << 20) | (b[o] << 16) | (b[o + 1] << 8) | b[o + 2]
            return ((b[o + 3] & 0x0F) << 24) | (b[o + 4] << 16) | (b[o + 5] << 8) | b[o + 6]
        o += 4 * bit
        return struct.unpack(">I", b[o:o + 4])[0]

    def lookup(self, ip):
        addr = ipaddress.ip_address(ip)
        packed = addr.packed
        if addr.version == 4:
            node, bits = self.v4_start, 32
        else:
            node, bits = 0, 128
        for i in range(bits):
            if node >= self.nodes:
                break
            bit = (packed[i >> 3] >> (7 - (i & 7))) & 1
            node = self._record(node, bit)
        if node <= self.nodes:          # == nodes means "not in the database"
            return None
        offset = node - self.nodes + self.tree_size
        return self._decode(offset, self.data_start)[0]

    # ---------------------------------------------------------------- data
    def _size(self, o, ctrl):
        size = ctrl & 0x1F
        b = self.buf
        if size == 29:
            return 29 + b[o], o + 1
        if size == 30:
            return 285 + ((b[o] << 8) | b[o + 1]), o + 2
        if size == 31:
            return 65821 + ((b[o] << 16) | (b[o + 1] << 8) | b[o + 2]), o + 3
        return size, o

    def _uint(self, o, n):
        v = 0
        for i in range(n):
            v = (v << 8) | self.buf[o + i]
        return v

    def _decode(self, o, base):
        """Decode the value at o. Pointers are counted from base (the data section)."""
        b = self.buf
        ctrl = b[o]
        o += 1
        t = ctrl >> 5
        if t == 1:                                    # pointer
            ss, v = (ctrl >> 3) & 3, ctrl & 7
            if ss == 0:
                p = (v << 8) | b[o]; o += 1
            elif ss == 1:
                p = ((v << 16) | (b[o] << 8) | b[o + 1]) + 2048; o += 2
            elif ss == 2:
                p = ((v << 24) | (b[o] << 16) | (b[o + 1] << 8) | b[o + 2]) + 526336; o += 3
            else:
                p = struct.unpack(">I", b[o:o + 4])[0]; o += 4
            val, _ = self._decode(base + p, base)
            return val, o
        if t == 0:                                    # extended type
            t = 7 + b[o]
            o += 1
        size, o = self._size(o, ctrl)
        if t == 2:
            return b[o:o + size].decode("utf-8", "replace"), o + size
        if t == 3:
            return struct.unpack(">d", b[o:o + 8])[0], o + 8
        if t == 4:
            return bytes(b[o:o + size]), o + size
        if t in (5, 6, 9, 10):
            return self._uint(o, size), o + size
        if t == 8:
            v = self._uint(o, size)
            if size == 4 and v & 0x80000000:
                v -= 1 << 32
            return v, o + size
        if t == 7:
            out = {}
            for _ in range(size):
                k, o = self._decode(o, base)
                v, o = self._decode(o, base)
                out[k] = v
            return out, o
        if t == 11:
            out = []
            for _ in range(size):
                v, o = self._decode(o, base)
                out.append(v)
            return out, o
        if t == 14:
            return bool(size), o
        if t == 15:
            return struct.unpack(">f", b[o:o + 4])[0], o + 4
        return None, o


_reader, _lock, _tried = None, threading.Lock(), [0.0]


def _get():
    global _reader
    import time
    with _lock:
        if _reader is None and time.time() - _tried[0] > 600 and DB_PATH.is_file():
            _tried[0] = time.time()
            try:
                _reader = Reader(DB_PATH)
            except Exception:
                _reader = None
        return _reader


def town(ip):
    """(lat, lon, "Harrisburg, Pennsylvania") for a public address, or None. Nothing is stored."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast:
        return None
    r = _get()
    if not r:
        return None
    try:
        rec = r.lookup(addr) or {}
    except Exception:
        return None
    city = ((rec.get("city") or {}).get("names") or {}).get("en", "")
    subs = rec.get("subdivisions") or []
    region = ((subs[0] if subs else {}).get("names") or {}).get("en", "")
    loc = rec.get("location") or {}
    lat, lon = loc.get("latitude"), loc.get("longitude")
    if not city or lat is None or lon is None:
        return None
    country = (rec.get("country") or {}).get("iso_code", "")
    name = f"{city}, {region}" if region and country == "US" else (f"{city}, {region}" if region else city)
    return (round(float(lat), 2), round(float(lon), 2), name)


def available():
    return _get() is not None
