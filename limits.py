"""Process-local safety limits for the single-worker Render service."""
from collections import deque
from threading import Lock
from time import monotonic


class Budget:
    def __init__(self):
        self.lock = Lock()
        self.calls = deque()
        self.starts = deque()

    def start(self, owner):
        with self.lock:
            now = monotonic()
            while self.starts and self.starts[0][0] <= now - 3600:
                self.starts.popleft()
            if len(self.starts) >= 6 or sum(user == owner for _, user in self.starts) >= 2:
                raise ValueError("Hourly Gemini limit reached. Try publisher excerpts or the offline demo.")
            self.starts.append((now, owner))

    def consume(self):
        with self.lock:
            now = monotonic()
            while self.calls and self.calls[0] <= now - 86400:
                self.calls.popleft()
            if len(self.calls) >= 30:
                raise ValueError("Shared daily Gemini limit reached. Try publisher excerpts or the offline demo.")
            self.calls.append(now)


shared_budget = Budget()
