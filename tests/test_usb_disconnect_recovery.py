# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic queue tests and threaded fake-hardware recovery tests."""
import logging
import threading
import time
import unittest
from types import SimpleNamespace

from library.usb_disconnect_recovery import (
    ConnectionLost, DisplayRecovery, RecoveryQueue, recovery_enabled,
)


def until(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError('condition did not become true before deadline')


class FakeLCD:
    def __init__(self, queue, events):
        self.queue = queue
        self.events = events
        self.lcd_serial = None
        self.bound = None
        self.unrelated = 'COM99'
        self.fail_next_write = False
        self.reset_fail_once = False
        self.attempts = 0

    def openSerial(self):
        self.queue.check_attempt()
        self.attempts += 1
        if self.bound is None:
            raise ConnectionLost('Bound connector not present')
        self.lcd_serial = SimpleNamespace(port=self.bound, is_open=True)
        self.events.append(('open', self.bound))

    def closeSerial(self):
        if self.lcd_serial is not None:
            self.events.append(('close', self.lcd_serial.port))
        self.lcd_serial = None

    def verify_bound_port(self):
        if self.lcd_serial is None or self.bound != self.lcd_serial.port:
            raise ConnectionLost('Bound COM changed or disappeared')

    def InitializeComm(self):
        self.write('hello')

    def Reset(self):
        self.write('reset')
        self.closeSerial()
        if self.reset_fail_once:
            self.reset_fail_once = False
            raise ConnectionLost('Still enumerating after reset')
        self.openSerial()

    def write(self, payload):
        self.queue.check_attempt()
        self.verify_bound_port()
        if self.fail_next_write:
            self.fail_next_write = False
            self.events.append(('failed', payload))
            raise ConnectionLost('Serial write timeout')
        self.events.append((self.lcd_serial.port, payload))

    def send(self, payload):
        self.queue.put((self.write, (payload,)))


class FakeDisplay:
    def __init__(self, q, events):
        self.lcd = FakeLCD(q, events)

    def turn_on(self):
        for p in ('on', 'brightness', 'orientation'):
            self.lcd.send(p)

    def turn_off(self):
        self.lcd.send('off')

    def display_static_images(self):
        self.lcd.send('background')

    def display_static_text(self):
        self.lcd.send('text')


class QueueTests(unittest.TestCase):
    def test_feature_is_explicit_opt_in(self):
        config = {'display': {'REVISION': 'A', 'USB_LOCATION_PATH': 'USB(1)'}}
        self.assertFalse(recovery_enabled(config, 'win32'))
        config['display']['KEEP_RUNNING_ON_DISCONNECT'] = True
        self.assertTrue(recovery_enabled(config, 'win32'))
        self.assertFalse(recovery_enabled(config, 'linux'))
        config['display']['REVISION'] = 'B'
        self.assertFalse(recovery_enabled(config, 'win32'))
        config['display']['REVISION'] = 'A'
        config['display']['USB_LOCATION_PATH'] = ''
        self.assertFalse(recovery_enabled(config, 'win32'))
        config['display']['USB_LOCATION_PATH'] = 'USB(1)'
        config['display']['KEEP_RUNNING_ON_DISCONNECT'] = 'false'
        self.assertFalse(recovery_enabled(config, 'win32'))

    def test_offline_never_accumulates(self):
        q = RecoveryQueue()
        with q.producer(0):
            for i in range(1000):
                self.assertFalse(q.put((lambda: None, ())))
        self.assertEqual(q.qsize(), 0)

    def test_queue_bounded_and_stale_generation_fenced(self):
        q = RecoveryQueue(max_jobs=2)
        self.assertTrue(q.mark(0, 'connected'))
        job = (lambda: None, ())
        with q.producer(0):
            self.assertTrue(q.put(job))
            self.assertTrue(q.put(job))
            self.assertFalse(q.put(job))
            self.assertEqual(q.qsize(), 2)
            self.assertTrue(q.fault(0))
            self.assertEqual(q.qsize(), 0)
            self.assertTrue(q.mark(1, 'connected'))
            self.assertFalse(q.put(job))
        with q.producer(1):
            self.assertTrue(q.put(job))
        self.assertEqual(q.take(1), job)
        self.assertEqual(q.qsize(), 0)

    def test_direct_mode_is_worker_only_and_bypasses_offline_gate(self):
        q = RecoveryQueue()
        calls = []
        with self.assertRaises(RuntimeError):
            with q.direct():
                pass
        q.set_owner()
        with q.direct():
            self.assertTrue(q.put((calls.append, ('scene',))))
        self.assertEqual(calls, ['scene'])
        self.assertTrue(q.empty())

    def test_stop_cannot_be_undone(self):
        q = RecoveryQueue()
        stop = q.request('stop')
        q.request('run', force=True)
        self.assertEqual(q.snapshot()[:2], ('stop', stop))
        self.assertIsNone(q.wait_tick(None, 0))

    def test_slow_sensor_old_session_cannot_enqueue_after_reconnect(self):
        q = RecoveryQueue()
        q.mark(0, 'connected')
        started = threading.Event()
        release = threading.Event()
        results = []
        def old_producer():
            with q.producer(0):
                started.set()
                release.wait(2)
                results.append(q.put((lambda: None, ())))
        t = threading.Thread(target=old_producer)
        t.start()
        self.assertTrue(started.wait(1))
        q.fault(0)
        q.mark(1, 'connected')
        release.set()
        t.join(1)
        self.assertEqual(results, [False])
        self.assertTrue(q.empty())


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.q = RecoveryQueue()
        self.events = []
        self.states = []
        self.display = FakeDisplay(self.q, self.events)
        self.lcd = self.display.lcd
        self.worker = DisplayRecovery(self.q, self.display, logging.getLogger('test'),
                                      lambda state, port: self.states.append((state, port)),
                                      retry_seconds=0.02, probe_seconds=0.02)
        self.addCleanup(self.cleanup_worker)

    def cleanup_worker(self):
        if self.worker._thread is not None:
            self.worker.stop(2)
            self.worker._thread.join(2)
            self.assertFalse(self.worker._thread.is_alive())

    def connected(self):
        return self.q.snapshot()[2] == 'connected'

    def submit(self, payload):
        with self.q.producer(self.q.snapshot()[1]):
            return self.q.put((self.lcd.write, (payload,)))

    def test_start_absent_and_replug_new_com_no_unrelated_port(self):
        self.worker.start()
        until(lambda: ('waiting', '') in self.states)
        self.assertTrue(self.worker._thread.is_alive())
        self.assertFalse(self.connected())
        self.assertEqual(self.events, [])
        self.lcd.bound = 'COM3'
        until(self.connected)
        self.assertIn(('COM3', 'orientation'), self.events)
        self.assertIn(('COM3', 'background'), self.events)
        self.assertIn(('COM3', 'text'), self.events)
        self.lcd.bound = None
        until(lambda: not self.connected())
        self.assertFalse(self.submit('stale'))
        self.lcd.bound = 'COM7'
        until(self.connected)
        until(lambda: ('connected', 'COM7') in self.states)
        self.assertTrue(self.submit('fresh'))
        until(lambda: ('COM7', 'fresh') in self.events)
        self.assertNotIn(('open', 'COM99'), self.events)
        self.assertNotIn(('COM7', 'stale'), self.events)
        self.assertLess(self.events.index(('COM7', 'text')), self.events.index(('COM7', 'fresh')))

    def test_serial_timeout_reconnects_and_replays_scene(self):
        self.lcd.bound = 'COM3'
        self.worker.start()
        until(self.connected)
        old = self.q.snapshot()[1]
        self.lcd.fail_next_write = True
        self.assertTrue(self.submit('bad frame'))
        until(lambda: self.q.snapshot()[1] > old and self.connected())
        self.assertIn(('failed', 'bad frame'), self.events)
        self.assertGreaterEqual(self.events.count(('COM3', 'background')), 2)
        self.assertEqual(self.events.count(('COM3', 'bad frame')), 0)

    def test_reset_once_then_retry_when_port_is_still_enumerating(self):
        self.lcd.bound = 'COM3'
        self.lcd.reset_fail_once = True
        self.worker.start()
        until(self.connected)
        self.assertEqual(self.events.count(('COM3', 'reset')), 1)
        self.assertIn(('COM3', 'text'), self.events)

    def test_suspend_resume_restores_without_extra_reset(self):
        self.lcd.bound = 'COM3'
        self.worker.start()
        until(self.connected)
        self.assertTrue(self.worker.suspend())
        self.assertIn(('COM3', 'off'), self.events)
        attempts = self.lcd.attempts
        self.lcd.bound = 'COM8'
        time.sleep(0.06)
        self.assertEqual(self.lcd.attempts, attempts)
        self.worker.resume()
        until(self.connected)
        self.assertIn(('COM8', 'orientation'), self.events)
        self.assertNotIn(('COM8', 'reset'), self.events)

    def test_resume_without_suspend_notification_reinitializes(self):
        self.lcd.bound = 'COM3'
        self.worker.start()
        until(self.connected)
        old = self.q.snapshot()[1]
        self.worker.resume()
        until(lambda: self.q.snapshot()[1] > old and self.connected())
        self.assertEqual(self.events.count(('COM3', 'background')), 2)

    def test_exit_while_missing(self):
        self.worker.start()
        until(lambda: ('waiting', '') in self.states)
        self.assertTrue(self.worker.stop(1))
        self.worker._thread.join(1)
        self.assertFalse(self.worker._thread.is_alive())
        self.assertEqual(self.events, [])

    def test_periodic_long_interval_refreshes_after_reconnect(self):
        self.lcd.bound = 'COM3'
        self.worker.start()
        until(self.connected)
        producer = threading.Thread(target=lambda: self.q.run_periodic(3600, lambda: self.lcd.send('sensor')), daemon=True)
        producer.start()
        try:
            until(lambda: ('COM3', 'sensor') in self.events)
            self.lcd.bound = 'COM9'
            until(lambda: ('COM9', 'sensor') in self.events)
            self.assertLess(self.events.index(('COM9', 'text')), self.events.index(('COM9', 'sensor')))
        finally:
            self.worker.stop(1)
            producer.join(1)
            self.assertFalse(producer.is_alive())

    def test_exit_interrupts_long_reset_delay(self):
        entered = threading.Event()
        def slow_reset():
            entered.set()
            self.q.interruptible_delay(30)
        self.lcd.Reset = slow_reset
        self.lcd.bound = 'COM3'
        self.worker.start()
        self.assertTrue(entered.wait(1))
        self.assertTrue(self.worker.stop(1))
        self.worker._thread.join(1)
        self.assertFalse(self.worker._thread.is_alive())


if __name__ == '__main__':
    unittest.main(verbosity=2)
