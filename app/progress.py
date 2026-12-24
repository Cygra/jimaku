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
        if name == "encode":
            changes.setdefault("encode_eta", None)
        # Keep the legacy single-step fields for older clients.
        if self.active:
            name = next(reversed(self.active))
            value = self.active[name]
        self.update(stage=name, percent=value, active=dict(self.active), **changes)

    @contextmanager
    def stage(self, name):
        start = time.monotonic()
        attempt = start
        self.active[name] = 0
        self.publish(name, 0)

        def progress(fraction):
            nonlocal attempt
            value = min(int(fraction * 100), 99)
            changed = value > self.active[name] or fraction == 0
            changes = {}
            if name == "encode":
                # Use FFmpeg's unrounded position and only this encoder's run time.
                now = time.monotonic()
                if fraction == 0:
                    attempt = now
                spent = now - attempt
                if fraction > 0 and spent >= 2:
                    changes["encode_eta"] = time.time() + spent * (1 - fraction) / fraction
                    # Publish the first estimate even on long encodes still below 1%.
                    changed = changed or not self.job.get("encode_eta")
            if changed:
                self.active[name] = value
                self.publish(name, value, **changes)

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
