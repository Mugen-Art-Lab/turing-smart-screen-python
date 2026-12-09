# SPDX-License-Identifier: GPL-3.0-or-later
"""Integration tests against patched Rev.A transport (fake serial and PnP)."""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import serial
from PIL import Image
import library
from library.lcd.lcd_comm import LcdComm
from library.lcd.lcd_comm_rev_a import LcdCommRevA, Command
from library.usb_disconnect_recovery import RecoveryQueue, ConnectionLost
from library.usb_location import UsbLocationError


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.q = RecoveryQueue()
        self.lcd = LcdCommRevA(com_port='COM3', update_queue=self.q)
        self.fake_config = SimpleNamespace(CONFIG_DATA={'display': {
            'REVISION': 'A', 'USB_LOCATION_PATH': 'PCIROOT(0)#USBROOT(0)#USB(1)',
        }})

    def config_patches(self):
        return (patch.object(library, 'config', self.fake_config, create=True),
                patch.dict(sys.modules, {'library.config': self.fake_config}))

    def test_constructor_does_not_open_in_managed_mode(self):
        with patch.object(LcdComm, 'openSerial') as open_port:
            managed = LcdCommRevA(update_queue=RecoveryQueue())
            open_port.assert_not_called()
            self.assertIsNone(managed.lcd_serial)
            legacy = LcdCommRevA()
            open_port.assert_called_once()
            self.assertIsNone(legacy.lcd_serial)

    def test_open_resolves_bound_com_and_sets_finite_timeout(self):
        one, two = self.config_patches()
        handle = Mock(port='COM7', is_open=True)
        with one, two, patch('library.usb_location.resolve_com_port', return_value='COM7') as resolve, \
                patch('serial.Serial', return_value=handle) as open_port:
            self.lcd.openSerial()
            open_port.assert_called_once_with('COM7', 115200, timeout=1, write_timeout=1, rtscts=True)
            self.assertEqual(resolve.call_count, 2)
            self.assertIs(self.lcd.lcd_serial, handle)
            self.lcd.closeSerial()
            handle.close.assert_called_once()
            self.assertIsNone(self.lcd.lcd_serial)

    def test_missing_bound_socket_does_not_use_saved_com(self):
        one, two = self.config_patches()
        with one, two, patch('library.usb_location.resolve_com_port', side_effect=UsbLocationError('missing')), \
                patch('serial.Serial') as open_port:
            with self.assertRaises(ConnectionLost):
                self.lcd.openSerial()
            open_port.assert_not_called()
            self.assertIsNone(self.lcd.lcd_serial)

    def test_renumbering_between_resolution_and_open_fails_closed(self):
        one, two = self.config_patches()
        handle = Mock(port='COM3', is_open=True)
        with one, two, patch('library.usb_location.resolve_com_port', side_effect=['COM3', 'COM7']), \
                patch('serial.Serial', return_value=handle):
            with self.assertRaises(ConnectionLost):
                self.lcd.openSerial()
            handle.close.assert_called_once()
            handle.write.assert_not_called()
            self.assertIsNone(self.lcd.lcd_serial)

    def test_write_timeout_is_not_replayed_to_new_connection(self):
        handle = Mock(port='COM3', is_open=True)
        handle.write.side_effect = serial.SerialTimeoutException('timeout')
        self.lcd.lcd_serial = handle
        with patch.object(self.lcd, 'openSerial') as reopen:
            with self.assertRaises(ConnectionLost):
                self.lcd.WriteLine(b'123')
            reopen.assert_not_called()
        self.assertEqual(self.lcd.serial_write_failures, 1)

    def test_short_write_is_connection_failure(self):
        self.lcd.lcd_serial = Mock(port='COM3', is_open=True)
        self.lcd.lcd_serial.write.return_value = 2
        with self.assertRaises(ConnectionLost):
            self.lcd.WriteLine(b'123')
        self.assertEqual(self.lcd.serial_write_failures, 1)

    def test_bitmap_is_atomic_queue_job_and_recovery_discards_old_job(self):
        self.q.mark(0, 'connected')
        image = Image.new('RGB', (4, 4), 'red')
        with self.q.producer(0):
            self.lcd.DisplayPILImage(image)
        self.assertEqual(self.q.qsize(), 1)
        f, args = self.q.take(0)
        with patch.object(self.lcd, 'WriteLine') as write:
            f(*args)
            data = [call.args[0] for call in write.call_args_list]
            self.assertEqual(data[0][5], Command.DISPLAY_BITMAP)
            self.assertEqual(sum(map(len, data[1:])), 4 * 4 * 2)
        with self.q.producer(0):
            self.lcd.DisplayPILImage(image)
        self.q.fault(0)
        self.assertEqual(self.q.qsize(), 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
