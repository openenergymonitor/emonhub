"""Exercise the serial reader using a real local pseudo-terminal (no hardware)."""
import os
import select
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
from interfacers.EmonHubJeeInterfacer import EmonHubJeeInterfacer
from interfacers.EmonHubSerialInterfacer import EmonHubSerialInterfacer


@unittest.skipUnless(os.name == 'posix', 'requires a POSIX pseudo-terminal')
class SerialReaderTest(unittest.TestCase):
    def setUp(self):
        self.master, self.slave = os.openpty()
        self.reader = EmonHubSerialInterfacer('test-serial', os.ttyname(self.slave))
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, self.slave)
        self.addCleanup(self.reader.close)

    def receive(self, data):
        os.write(self.master, data)
        ready, _, _ = select.select([self.reader._ser], [], [], 1)
        self.assertTrue(ready, 'test bytes did not reach the serial port')
        return self.reader.read()

    def test_invalid_utf8_line_does_not_prevent_next_reading(self):
        self.assertFalse(self.receive(b'10 123\xff\r\n'))
        cargo = self.receive(b'10 456\r\n')
        self.assertEqual(cargo.nodeid, 10)
        self.assertEqual(cargo.realdata, ['456'])

    def test_invalid_partial_line_is_discarded_as_a_whole(self):
        self.assertFalse(self.receive(b'10 12\xff'))
        self.assertFalse(self.receive(b'34\r\n'))
        cargo = self.receive(b'11 567\r\n')
        self.assertEqual(cargo.nodeid, 11)
        self.assertEqual(cargo.realdata, ['567'])

    def test_valid_partial_line_is_reassembled(self):
        self.assertFalse(self.receive(b'10 12'))
        cargo = self.receive(b'34\r\n')
        self.assertEqual(cargo.nodeid, 10)
        self.assertEqual(cargo.realdata, ['1234'])

    def test_nodeoffset_preserves_all_values(self):
        self.reader.set(nodeoffset=42)
        cargo = self.receive(b'10 123\r\n')
        self.assertEqual(cargo.nodeid, 42)
        self.assertEqual(cargo.realdata, ['10', '123'])


@unittest.skipUnless(os.name == 'posix', 'requires a POSIX pseudo-terminal')
class JeeStartupTest(unittest.TestCase):
    def test_initializes_firmware_and_reads_the_next_packet(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)

        def send_firmware_response(_delay):
            ready, _, _ = select.select([master], [], [], 1)
            self.assertTrue(ready, 'Jee firmware query did not reach the serial port')
            self.assertEqual(os.read(master, 8), b'v')
            os.write(master, b'\r\nRFM69Pi.15 i15 g210 @ 433 MHz\r\n')
            ready, _, _ = select.select([slave], [], [], 1)
            self.assertTrue(ready, 'firmware response did not reach the receiver')

        with patch('interfacers.EmonHubJeeInterfacer.time.sleep', side_effect=send_firmware_response):
            reader = EmonHubJeeInterfacer('test-jee', os.ttyname(slave))
        self.addCleanup(reader.close)
        self.assertEqual(reader.info[0], 'RFM69Pi.15')
        self.assertIn('g210', reader.info[1])

        os.write(master, b'OK 10 123 (-67)\r\n')
        ready, _, _ = select.select([reader._ser], [], [], 1)
        self.assertTrue(ready, 'test packet did not reach the serial port')
        cargo = reader.read()
        self.assertEqual(cargo.nodeid, 10)
        self.assertEqual(cargo.realdata, [123])
        self.assertEqual(cargo.rssi, -67)


if __name__ == '__main__':
    unittest.main()
