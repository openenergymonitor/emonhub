"""VE.Direct text/HEX interleaving, using the production byte parser."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
from interfacers.EmonHubVEDirectInterfacer import EmonHubVEDirectInterfacer


# Asynchronous messages captured by the reporter of emonhub #160.
HEX_MESSAGES = b':ADBED001A0D5C\n:A0202000200000045\n'


def text_frame(fields):
    body = b''.join(b'\r\n' + k.encode() + b'\t' + v.encode() for k, v in fields)
    body += b'\r\nChecksum\t'
    return body + bytes([-sum(body) % 256])


def reader():
    with mock.patch.object(EmonHubVEDirectInterfacer, '_open_serial_port', return_value=None):
        return EmonHubVEDirectInterfacer('test-ve', toextract=['V', 'I'])


def feed(device, data):
    packets = []
    for byte in data:
        packet = device.input(bytes([byte]))
        if packet is not None:
            packets.append(packet)
    return packets


class TextHexTest(unittest.TestCase):
    def test_interrupted_frame_keeps_fields_and_checksum(self):
        fields = [('V', '13000'), ('I', '-120'), ('LOAD', 'ON')]
        frame = text_frame(fields)
        # Interrupt at every text byte boundary, including within labels,
        # values and CRLF, but not inside the binary checksum field.
        for offset in range(len(frame) - 1):
            with self.subTest(offset=offset):
                self.assertEqual(feed(reader(), frame[:offset] + HEX_MESSAGES + frame[offset:]), [dict(fields)])

    def test_hex_between_frames_does_not_pollute_next_checksum(self):
        first = [('V', '13000'), ('I', '-120')]
        second = [('V', '12900'), ('I', '-200')]
        self.assertEqual(feed(reader(), text_frame(first) + HEX_MESSAGES + text_frame(second)),
                         [dict(first), dict(second)])

    def test_checksum_byte_may_be_colon(self):
        # Choose a valid text field whose checksum byte is a literal ':'.
        fields = next([('V', str(v))] for v in range(100000)
                      if text_frame([('V', str(v))])[-1:] == b':')
        self.assertEqual(feed(reader(), text_frame(fields)), [dict(fields)])

    def test_invalid_text_checksum_is_still_rejected(self):
        valid = [('V', '12900')]
        frame = text_frame([('V', '13000')])
        invalid = frame[:-1] + bytes([(frame[-1] + 1) % 256])
        self.assertEqual(feed(reader(), text_frame(valid) + HEX_MESSAGES + invalid),
                         [dict(valid), {}])

    def test_plain_text_frames_are_unchanged(self):
        fields = [('V', '13000'), ('I', '-120')]
        self.assertEqual(feed(reader(), text_frame(fields)), [dict(fields)])


class SyncTest(unittest.TestCase):
    def test_partial_first_frame_is_discarded_quietly(self):
        # The port opens partway through a frame: skip it without an error.
        first = text_frame([('V', '13000'), ('I', '-120')])
        second = [('V', '12900'), ('I', '-200')]
        device = reader()
        with self.assertNoLogs('EmonHub', level='ERROR'):
            packets = feed(device, first[5:] + text_frame(second))
        self.assertEqual(packets, [dict(second)])


class SerialTimeoutTest(unittest.TestCase):
    def test_timeout_returns_none_without_exception(self):
        device = reader()
        device._ser = mock.Mock(port='/dev/ttyUSB0')
        device._ser.read.return_value = b''
        device.synced = True
        with self.assertLogs('EmonHub', level='WARNING') as logs:
            self.assertIsNone(device._read_serial())
        self.assertFalse(any(r.exc_info for r in logs.records))
        self.assertFalse(device.synced)

    def test_frame_cut_by_timeout_resyncs_quietly(self):
        frame = text_frame([('V', '13000')])
        second = [('V', '12900')]
        device = reader()
        device._ser = mock.Mock(port='/dev/ttyUSB0')
        device._ser.read.side_effect = (
            [bytes([b]) for b in text_frame(second)]
            + [bytes([b]) for b in frame[:10]] + [b'']
            # bytes lost during the gap, so the next frame's checksum fails
            + [bytes([b]) for b in frame[15:] + text_frame(second) * 2])
        self.assertEqual(device._read_serial(), dict(second))
        self.assertIsNone(device._read_serial())
        with self.assertNoLogs('EmonHub', level='ERROR'):
            self.assertEqual(device._read_serial(), dict(second))


if __name__ == '__main__':
    unittest.main()
