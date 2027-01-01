"""A dict for cached answers that is limited by memory, not only by the number of entries.

Jan 1, 2027: the caches were limited to 20,000, 5,000... entries, but an entry can be a whole article or 20 long
catalog records. On the 1 GB server Wysp grew to most of the memory and swap in two days. Callers keep using their
own lock, exactly as with a plain dict.
"""
import sys
from collections import OrderedDict

MB = 1024 * 1024


def rough_size(v, depth=8):
    """About how many bytes a cached answer takes, counting what's inside lists, tuples, sets and dicts."""
    n = sys.getsizeof(v)
    if depth:
        if isinstance(v, dict):
            n += sum(rough_size(k, 1) + rough_size(x, depth - 1) for k, x in v.items())
        elif isinstance(v, (list, tuple, set, frozenset)):
            n += sum(rough_size(x, depth - 1) for x in v)
    return n


class ByteCache(OrderedDict):
    """Oldest entries go first once the total passes max_bytes. Values are usually (expires, answer)."""

    def __init__(self, max_bytes):
        super().__init__()
        self.max_bytes, self.bytes, self._sizes = max_bytes, 0, {}

    def __setitem__(self, k, v):
        size = rough_size(k) + rough_size(v)
        if k in self:
            del self[k]
        if size > self.max_bytes:
            return
        super().__setitem__(k, v)
        self._sizes[k] = size
        self.bytes += size
        while self.bytes > self.max_bytes:
            del self[next(iter(self))]

    def __delitem__(self, k):
        super().__delitem__(k)
        self.bytes -= self._sizes.pop(k, 0)

    def pop(self, k, default=None):
        if k not in self:
            return default
        v = self[k]
        del self[k]
        return v

    def clear(self):
        super().clear()
        self._sizes.clear()
        self.bytes = 0
