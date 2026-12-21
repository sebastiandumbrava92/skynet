"""One window-scoped clock for lightweight motion subscribers."""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, Qt, QTimer


class MotionTicker(QObject):
    """Coalesce lightweight animation ticks onto one QTimer.

    Subscribers provide an interval in milliseconds or a callable that returns
    one. The timer runs at the smallest active interval and stops when the last
    subscriber unregisters.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._subscribers: dict[object, tuple[object, object, float]] = {}

    def register(self, key, interval, callback):
        self._subscribers[key] = (interval, callback, time.monotonic())
        self._sync()
        return key

    def unregister(self, key):
        self._subscribers.pop(key, None)
        self._sync()

    def clear(self):
        self._subscribers.clear()
        self._timer.stop()

    def interval(self):
        return self._timer.interval()

    def is_active(self):
        return self._timer.isActive()

    def has(self, key):
        return key in self._subscribers

    def _sync(self):
        if not self._subscribers:
            self._timer.stop()
            return
        smallest = min(self._interval_ms(value[0]) for value in self._subscribers.values())
        smallest = max(1, int(smallest))
        if self._timer.interval() != smallest:
            self._timer.setInterval(smallest)
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self):
        now = time.monotonic()
        for key, subscription in tuple(self._subscribers.items()):
            # An earlier callback may remove or replace another subscriber.
            # Never resurrect it from this tick's snapshot.
            if self._subscribers.get(key) is not subscription:
                continue
            interval, callback, last = subscription
            delay = max(1, int(self._interval_ms(interval))) / 1000.0
            if now - last < delay:
                continue
            # Preserve the scheduled phase instead of accumulating each
            # timer's lateness. Drop missed frames after a stall, but keep the
            # remainder so the next frame resumes the original cadence.
            elapsed = now - last
            scheduled = now - (elapsed % delay)
            current = (interval, callback, scheduled)
            self._subscribers[key] = current
            try:
                callback()
            except RuntimeError:
                if self._subscribers.get(key) is current:
                    self._subscribers.pop(key, None)
        self._sync()

    @staticmethod
    def _interval_ms(value) -> float:
        if callable(value):
            try:
                value = value()
            except RuntimeError:
                return 1000.0
        try:
            return float(value)
        except (TypeError, ValueError):
            return 1000.0
