import io
import json
import socket
import struct
import unittest
import wave

from voice_link.protocol import (MAX_AUDIO_BYTES, MAX_FRAMES, MAX_HEADER_BYTES,
                                 ProtocolError, encode_frame, make_wav,
                                 receive_frame, wav_pcm)

MESSAGE_ID = "a" * 32


class FragmentedSocket:
    def __init__(self, data):
        self.data = data

    def recv(self, size):
        chunk, self.data = self.data[:min(size, 3)], self.data[min(size, 3):]
        return chunk


class ProtocolTests(unittest.TestCase):
    def test_fragmented_frame(self):
        payload = make_wav(b"\x01\x00" * 100)
        header = {"type": "audio", "id": MESSAGE_ID, "size": len(payload)}
        self.assertEqual(receive_frame(FragmentedSocket(encode_frame(header, payload))), (header, payload))

    def test_coalesced_frames(self):
        ack = {"type": "ack", "id": MESSAGE_ID, "size": 0, "ok": True}
        stream = FragmentedSocket(encode_frame(ack) * 2)
        self.assertEqual(receive_frame(stream), (ack, b""))
        self.assertEqual(receive_frame(stream), (ack, b""))

    def test_reject_bad_headers_before_payload_read(self):
        for header in [[], {}, {"type": "audio", "id": "../../evil", "size": 4},
                       {"type": "audio", "id": MESSAGE_ID, "size": MAX_AUDIO_BYTES + 1},
                       {"type": "audio", "id": MESSAGE_ID, "size": True},
                       {"type": "unknown", "id": MESSAGE_ID, "size": 0},
                       {"type": "ack", "id": MESSAGE_ID, "size": 0, "ok": "yes"}]:
            with self.subTest(header=header):
                data = json.dumps(header).encode()
                with self.assertRaises(ProtocolError):
                    receive_frame(FragmentedSocket(struct.pack("!I", len(data)) + data))

    def test_oversized_header_and_invalid_json(self):
        for data in [struct.pack("!I", MAX_HEADER_BYTES + 1), struct.pack("!I", 1) + b"{",
                     struct.pack("!I", 1) + b"\xff"]:
            with self.assertRaises(ProtocolError):
                receive_frame(FragmentedSocket(data))

    def test_truncated_transfer(self):
        header = {"type": "audio", "id": MESSAGE_ID, "size": 10}
        frame = encode_frame(header, b"x" * 10)
        with self.assertRaises(EOFError):
            receive_frame(FragmentedSocket(frame[:-1]))

    def test_wav_validation(self):
        pcm = b"\x01\x00" * 100
        data = make_wav(pcm)
        self.assertEqual(wav_pcm(data), pcm)
        for invalid in [b"", b"not audio", data[:-2]]:
            with self.assertRaises(ProtocolError):
                wav_pcm(invalid)
        for invalid in [b"", b"x", b"xx" * (MAX_FRAMES + 1)]:
            with self.assertRaises(ProtocolError):
                make_wav(invalid)
        bad = io.BytesIO()
        with wave.open(bad, "wb") as wav:
            wav.setnchannels(2)
            wav.setsampwidth(2)
            wav.setframerate(44100)
            wav.writeframes(b"\x00" * 400)
        with self.assertRaises(ProtocolError):
            wav_pcm(bad.getvalue())


if __name__ == "__main__":
    unittest.main()
