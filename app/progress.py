"""Concurrent pipeline stages, with one public status snapshot per change."""

import time
from contextlib import contextmanager


class Progress:
    def __init__(self, job, update):
        self.job = job
        self.update = update
        self.origin = time.monotonic()
        self.active = {}
        self.intervals = {}

    def publish(self, name, value, **changes):
        # Keep the legacy single-step fields for older clients.
        if self.active:
            name = next(reversed(self.active))
            value = self.active[name]
        self.update(stage=name, percent=value, active=dict(self.active), **changes)

    @contextmanager
    def stage(self, name):
        start = time.monotonic()
        self.active[name] = 0
        self.publish(name, 0)

        def progress(fraction):
            value = min(int(fraction * 100), 99)
            if value > self.active[name] or fraction == 0:
                self.active[name] = value
                self.publish(name, value)

        try:
            yield progress
        except BaseException:
            self.active.pop(name)
            raise
        else:
            end = time.monotonic()
            self.active.pop(name)
            self.intervals[name] = [round(start - self.origin, 3), round(end - self.origin, 3)]
            self.publish(
                name,
                100,
                intervals=dict(self.intervals),
                times={**self.job["times"], name: round(end - start, 2)},
            )
