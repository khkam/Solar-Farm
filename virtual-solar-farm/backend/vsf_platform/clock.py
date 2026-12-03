"""The sole source of business time; real time is only used for elapsed playback."""
import math
import time
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))


def iso(ts: int | float) -> str:
    return datetime.fromtimestamp(ts, TZ).isoformat(timespec='seconds')


def timestamp(value: str) -> int:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError('Time must include a timezone, for example +08:00')
    return int(parsed.timestamp())


class SimClock:
    def __init__(self, at: float, speed: float = 1, paused: bool = False):
        self.base, self.real = float(at), time.monotonic()
        self.speed, self.paused = speed, paused

    def now(self) -> float:
        return self.base if self.paused else self.base + (time.monotonic() - self.real) * self.speed

    def set(self, *, at=None, speed=None, paused=None):
        current = self.now()
        target = current if at is None else float(at)
        if not math.isfinite(target) or target < current:
            raise ValueError('Backward time requires an operator reset')
        if speed is not None and (not math.isfinite(speed) or speed < 0):
            raise ValueError('speed must be finite and nonnegative')
        self.base, self.real = target, time.monotonic()
        if speed is not None:
            self.speed = speed
        if paused is not None:
            self.paused = paused

    def advance(self, seconds: float):
        if seconds < 0:
            raise ValueError('Cannot advance backwards')
        self.set(at=self.now() + seconds)
