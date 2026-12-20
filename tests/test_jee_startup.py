"""Check the Jee firmware probe with a simulated radio on a local serial port."""
import os
import select
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
from interfacers.EmonHubJeeInterfacer import EmonHubJeeInterfacer


@unittest.skipUnless(os.name == 'posix', 'requires a POSIX pseudo-terminal')
class JeeFirmwareTest(unittest.TestCase):
    def start_radio(self, reply):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)

        def answer_query(_delay):
            self.assertTrue(select.select([master], [], [], 1)[0])
            self.assertEqual(os.read(master, 8), b'v')
            os.write(master, reply)
            self.assertTrue(select.select([slave], [], [], 1)[0])

        with patch('interfacers.EmonHubJeeInterfacer.time.sleep', side_effect=answer_query):
            reader = EmonHubJeeInterfacer('test-jee', os.ttyname(slave))
        self.addCleanup(reader.close)
        return master, reader

    def check_recovery(self, reply):
        master, reader = self.start_radio(reply)
        self.assertEqual(reader.info, ['', ''])
        os.write(master, b'OK 10 123 45 (-67)\r\n')
        self.assertTrue(select.select([reader._ser], [], [], 1)[0])
        packet = reader.read()
        self.assertEqual(packet.nodeid, 10)
        self.assertEqual(packet.realdata, [123, 45])
        self.assertEqual(packet.rssi, -67)

    def test_corrupt_first_line(self):
        self.check_recovery(b'\xff\r\nRFM69Pi.15 i15 g210 @ 433 MHz\r\n')

    def test_corrupt_settings(self):
        self.check_recovery(b'\r\nRFM69Pi.15 i15 g2\xff10 @ 433 MHz\r\n')

    def test_valid_settings(self):
        _, reader = self.start_radio(b'\r\nRFM69Pi.15 i15 g210 @ 433 MHz\r\n')
        self.assertEqual(reader.info, ['RFM69Pi.15', ' i15 g210 @ 433 MHz'])
