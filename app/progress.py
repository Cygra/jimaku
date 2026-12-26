"""Concurrent pipeline stages, with one public status snapshot per change."""

import time
from contextlib import contextmanager


class TransferRate:
    """Measure successive byte counts on one transfer, not the whole machine."""

    def __init__(self):
        self.start = time.monotonic()
        self.sent = 0

    def sample(self, sent):
        now = time.monotonic()
        elapsed = now - self.start
        if elapsed < 0.5 or sent <= self.sent:
            return None
        speed = round((sent - self.sent) / elapsed)
        self.start, self.sent = now, sent
        return {"bps": speed, "at": time.time()}


class Progress:
    def __init__(self, job, update):
        self.job = job
        self.update = update
        self.origin = time.monotonic()
        self.active = {}
        self.intervals = {}
        self.transfers = {}

    def publish(self, name, value, **changes):
        if name == "encode":
            changes.setdefault("encode_eta", None)
        # Keep the legacy single-step fields for older clients.
        if self.active:
            name = next(reversed(self.active))
            value = self.active[name]
        self.update(
            stage=name,
            percent=value,
            active=dict(self.active),
            transfers=dict(self.transfers),
            **changes,
        )

    @contextmanager
    def stage(self, name):
        start = time.monotonic()
        attempt = start
        self.active[name] = 0
        self.publish(name, 0)

        def progress(fraction, *, transfer=None):
            nonlocal attempt
            value = min(int(fraction * 100), 99)
            changed = value > self.active[name] or fraction == 0
            if transfer is not None:
                self.transfers[name] = transfer
                changed = True
            elif self.transfers.pop(name, None):
                changed = True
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
                self.active[name] = max(value, self.active[name]) if fraction else 0
                self.publish(name, value, **changes)

        try:
            yield progress
        except BaseException:
            self.active.pop(name)
            self.transfers.pop(name, None)
            raise
        else:
            end = time.monotonic()
            self.active.pop(name)
            self.transfers.pop(name, None)
            self.intervals[name] = [round(start - self.origin, 3), round(end - self.origin, 3)]
            self.publish(
                name,
                100,
                intervals=dict(self.intervals),
                times={**self.job["times"], name: round(end - start, 2)},
            )
