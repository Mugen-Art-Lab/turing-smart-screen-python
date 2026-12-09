# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional Windows Rev.A physical-connector connection lifecycle.

Mugen Art Lab Edition, based on turing-smart-screen-python (Matthieu Houdebine
and contributors). Only the monitor opts into this queue; legacy clients keep
using the original queue and serial behavior.
"""
from collections import deque
from contextlib import contextmanager
import threading
import time

EDITION = "Turing System Monitor - Mugen Art Lab Edition"
OPTION = "KEEP_RUNNING_ON_DISCONNECT"


def recovery_enabled(config_data, platform):
    display = config_data.get("display", {})
    return (platform == "win32" and display.get("REVISION") == "A"
            and bool(str(display.get("USB_LOCATION_PATH") or "").strip())
            and display.get(OPTION) is True)


class ConnectionLost(OSError):
    """The active physical connection cannot safely accept more data."""


class RecoveryQueue:
    """A bounded queue of complete jobs, fenced by connection generation.

    Only the worker executes I/O. During initialization/shutdown it executes
    its own queued commands immediately; producers may enqueue only under
    a live generation token. Old producers cannot enqueue into a new session.
    """
    def __init__(self, max_jobs=128):
        if max_jobs < 1:
            raise ValueError("max_jobs must be positive")
        self._cv = threading.Condition()
        self._jobs = deque()
        self._local = threading.local()
        self._owner = None
        self._direct = False
        self._epoch = 0
        self._mode = "run"
        self._state = "waiting"
        self._reset = True
        self._ack = -1
        self.max_jobs = max_jobs
        self.dropped = 0

    def snapshot(self):
        with self._cv:
            return self._mode, self._epoch, self._state, self._reset

    def set_owner(self):
        self._owner = threading.get_ident()

    @contextmanager
    def direct(self):
        if self._owner != threading.get_ident():
            raise RuntimeError("Only the connection worker may use direct I/O")
        previous = self._direct
        self._direct = True
        try:
            yield
        finally:
            self._direct = previous

    @contextmanager
    def producer(self, epoch):
        previous = getattr(self._local, "epoch", None)
        self._local.epoch = epoch
        try:
            yield
        finally:
            self._local.epoch = previous

    def put(self, job):
        if self._owner == threading.get_ident() and self._direct:
            f, args = job
            f(*args)
            return True
        with self._cv:
            if (self._mode != "run" or self._state != "connected" or
                    getattr(self._local, "epoch", None) != self._epoch):
                return False
            if len(self._jobs) >= self.max_jobs:
                self.dropped += 1
                return False
            self._jobs.append(job)
            self._cv.notify_all()
            return True

    def empty(self):
        with self._cv:
            return not self._jobs

    def qsize(self):
        with self._cv:
            return len(self._jobs)

    def take(self, epoch, timeout=0.5):
        with self._cv:
            self._cv.wait_for(lambda: self._epoch != epoch or bool(self._jobs), timeout)
            if self._epoch == epoch and self._mode == "run" and self._state == "connected" and self._jobs:
                return self._jobs.popleft()
            return None

    def mark(self, epoch, state):
        with self._cv:
            if self._epoch != epoch or self._mode != "run":
                return False
            self._state = state
            self._cv.notify_all()
            return True

    def request(self, mode, force=False):
        if mode not in ("run", "sleep", "stop"):
            raise ValueError(mode)
        with self._cv:
            if self._mode == "stop" or (self._mode == mode and not force):
                return self._epoch
            self._epoch += 1
            self._mode = mode
            self._state = {"run": "waiting", "sleep": "sleeping", "stop": "stopping"}[mode]
            self._jobs.clear()
            self._cv.notify_all()
            return self._epoch

    def fault(self, epoch):
        with self._cv:
            if self._epoch != epoch or self._mode != "run":
                return False
            self._epoch += 1
            self._state = "waiting"
            self._reset = True
            self._jobs.clear()
            self._cv.notify_all()
            return True

    def reset_consumed(self, epoch):
        with self._cv:
            if self._epoch == epoch and self._mode == "run":
                self._reset = False

    def wait_change(self, epoch, seconds=None):
        with self._cv:
            return self._cv.wait_for(lambda: self._epoch != epoch, seconds)

    def interruptible_delay(self, seconds):
        """Used by Rev.A.Reset only inside a recovery attempt."""
        epoch = getattr(self._local, "attempt_epoch", None)
        if epoch is None or self.wait_change(epoch, seconds):
            raise ConnectionLost("Reset interrupted by sleep or shutdown")

    def set_attempt(self, epoch):
        self._local.attempt_epoch = epoch

    def check_attempt(self):
        epoch = getattr(self._local, "attempt_epoch", None)
        if epoch is not None and self.snapshot()[:2] != ("run", epoch):
            raise ConnectionLost("Initialization interrupted by sleep or shutdown")

    def acknowledge(self, epoch):
        with self._cv:
            self._ack = max(self._ack, epoch)
            self._cv.notify_all()

    def wait_ack(self, epoch, timeout):
        with self._cv:
            return self._cv.wait_for(lambda: self._ack >= epoch, timeout)

    def wait_tick(self, previous, due):
        """Periodic jobs wake immediately for a new connection, otherwise on interval."""
        with self._cv:
            while True:
                if self._mode == "stop":
                    return None
                if self._mode == "run" and self._state == "connected":
                    now = time.monotonic()
                    if previous != self._epoch or now >= due:
                        return self._epoch
                    self._cv.wait(max(0, due - now))
                else:
                    self._cv.wait()

    def run_periodic(self, interval, action):
        previous = None
        due = 0.0
        while True:
            epoch = self.wait_tick(previous, due)
            if epoch is None:
                return
            with self.producer(epoch):
                action()
            previous = epoch
            due = time.monotonic() + interval


class DisplayRecovery:
    """The single owner of the COM handle and its scene lifecycle.

    A successful open/HELLO/write sequence is not a firmware ACK. Rev.A
    classic hardware does not answer HELLO; the tray reports transport state.
    """
    def __init__(self, queue, display, logger, status=None, reset=True,
                 retry_seconds=3.0, probe_seconds=3.0):
        self.queue = queue
        self.display = display
        self.lcd = display.lcd
        self.log = logger
        self.status = status or (lambda state, detail: None)
        self.reset = reset
        self.retry_seconds = retry_seconds
        self.probe_seconds = probe_seconds
        self._thread = None
        self._last_status = None
        self._last_error = None
        self._last_error_time = float('-inf')

    def _publish(self, state, detail=""):
        value = (state, detail)
        if self._last_status != value:
            self._last_status = value
            try:
                self.status(state, detail)
            except Exception:
                self.log.debug("Could not update recovery tray status", exc_info=True)

    def _report(self, exc):
        message = str(exc)
        now = time.monotonic()
        if message != self._last_error or now - self._last_error_time >= 60:
            self.log.warning("USB recovery waiting: %s", message)
            self._last_error = message
            self._last_error_time = now

    def _close(self):
        try:
            self.lcd.closeSerial()
        except Exception as exc:
            self._report(exc)

    def start(self):
        if self._thread is not None:
            raise RuntimeError("Recovery already started")
        self._thread = threading.Thread(target=self.run, name="USB_Recovery", daemon=True)
        self._thread.start()

    def suspend(self, timeout=2.0):
        epoch = self.queue.request("sleep")
        return self.queue.wait_ack(epoch, timeout)

    def resume(self):
        self.queue.request("run", force=True)

    def stop(self, timeout=3.0):
        epoch = self.queue.request("stop")
        return self.queue.wait_ack(epoch, timeout)

    def _switch_off(self):
        if getattr(self.lcd.lcd_serial, "is_open", False):
            try:
                self.lcd.verify_bound_port()
                with self.queue.direct():
                    self.display.turn_off()
            except Exception as exc:
                self._report(exc)
        self._close()

    def run(self):
        q = self.queue
        q.set_owner()
        live_epoch = None
        next_probe = 0.0
        try:
            while True:
                mode, epoch, _, reset_needed = q.snapshot()
                if mode != "run":
                    self._switch_off()
                    live_epoch = None
                    self._publish("sleeping" if mode == "sleep" else "stopping")
                    q.acknowledge(epoch)
                    if mode == "stop":
                        return
                    q.wait_change(epoch)
                    continue
                if live_epoch != epoch:
                    self._close()
                    live_epoch = None
                    if not q.mark(epoch, "recovering"):
                        continue
                    q.set_attempt(epoch)
                    try:
                        # Resolve only the saved physical connector; never a COM fallback.
                        self.lcd.openSerial()
                        self._publish("recovering", self.lcd.lcd_serial.port)
                        with q.direct():
                            if reset_needed and self.reset:
                                # One hardware reset per outage, not once per retry.
                                q.reset_consumed(epoch)
                                self.lcd.Reset()
                            self.lcd.InitializeComm()
                            self.display.turn_on()
                            self.display.display_static_images()
                            self.display.display_static_text()
                        q.check_attempt()
                        self.lcd.verify_bound_port()
                        if not q.mark(epoch, "connected"):
                            continue
                        live_epoch = epoch
                        self._last_error = None
                        next_probe = time.monotonic() + self.probe_seconds
                        self.log.info("Bound USB display restored on %s; live refresh resumed", self.lcd.lcd_serial.port)
                        self._publish("connected", self.lcd.lcd_serial.port)
                    except Exception as exc:
                        self._close()
                        if q.mark(epoch, "waiting"):
                            self._report(exc)
                            self._publish("waiting")
                            q.wait_change(epoch, self.retry_seconds)
                        continue
                    finally:
                        q.set_attempt(None)
                try:
                    if time.monotonic() >= next_probe:
                        self.lcd.verify_bound_port()
                        next_probe = time.monotonic() + self.probe_seconds
                    job = q.take(epoch)
                    if job is not None:
                        f, args = job
                        f(*args)
                except Exception as exc:
                    self._close()
                    live_epoch = None
                    self._report(exc)
                    if q.fault(epoch):
                        self._publish("waiting")
                        mode, new_epoch, _, _ = q.snapshot()
                        if mode == "run":
                            q.wait_change(new_epoch, self.retry_seconds)
        finally:
            self._close()
            _, epoch, _, _ = q.snapshot()
            q.acknowledge(epoch)
