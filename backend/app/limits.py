"""A small in-memory rate limit: at most `limit` uses per key in a sliding window."""
import time
from collections import defaultdict, deque

from fastapi import HTTPException


class RateLimit:
    def __init__(self, limit, seconds, message):
        self.limit, self.seconds, self.message = limit, seconds, message
        self.uses = defaultdict(deque)

    def check(self, key):
        """Raise 429 when the key has no uses left."""
        self.forget_old(key)
        if len(self.uses.get(key, ())) >= self.limit:
            wait = max(1, round(self.uses[key][0] + self.seconds - time.monotonic()))
            raise HTTPException(429, self.message, headers={"Retry-After": str(wait)})

    def add(self, key):
        self.uses[key].append(time.monotonic())
        if len(self.uses) > 5000:  # keep memory small when many different keys show up
            for old in list(self.uses):
                self.forget_old(old)

    def use(self, key):
        self.check(key)
        self.add(key)

    def forget_old(self, key):
        times = self.uses.get(key)
        while times and times[0] <= time.monotonic() - self.seconds:
            times.popleft()
        if times is not None and not times:
            del self.uses[key]
