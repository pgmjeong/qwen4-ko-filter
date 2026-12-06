import threading
import time


class TtlCache:
    def __init__(self, ttl_seconds, max_items=128, clock=time.monotonic):
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self._ttl = ttl_seconds
        self._max_items = max_items
        self._clock = clock
        self._items = {}
        self._lock = threading.Lock()

    def get(self, key, default=None):
        with self._lock:
            entry = self._items.get(key)
            if entry is None:
                return default
            value, expires_at = entry
            if expires_at <= self._clock():
                del self._items[key]
                return default
            return value

    def set(self, key, value):
        with self._lock:
            if len(self._items) >= self._max_items and key not in self._items:
                self._evict_oldest()
            self._items[key] = (value, self._clock() + self._ttl)

    def purge_expired(self):
        now = self._clock()
        with self._lock:
            expired = [k for k, (_, exp) in self._items.items() if exp <= now]
            for key in expired:
                del self._items[key]
            return len(expired)

    def _evict_oldest(self):
        oldest_key = min(self._items, key=lambda k: self._items[k][1])
        del self._items[oldest_key]

    def __len__(self):
        with self._lock:
            return len(self._items)
