"""Bounded TCP framing and the shared voice format. No hardware dependencies."""

import io
import json
import re
import struct
import wave

SAMPLE_RATE = 44100
MAX_SECONDS = 30
MAX_FRAMES = SAMPLE_RATE * MAX_SECONDS
MAX_AUDIO_BYTES = MAX_FRAMES * 2 + 4096
MAX_HEADER_BYTES = 4096
ID_PATTERN = re.compile(r"[0-9a-f]{32}\Z")


class ProtocolError(ValueError):
    pass


def valid_id(value):
    return isinstance(value, str) and ID_PATTERN.fullmatch(value) is not None


def validate_header(header):
    if not isinstance(header, dict) or not valid_id(header.get("id")):
        raise ProtocolError("Invalid message ID")
    size = header.get("size")
    if type(size) is not int or not 0 <= size <= MAX_AUDIO_BYTES:
        raise ProtocolError("Invalid payload length")
    kind = header.get("type")
    if kind == "audio":
        if size == 0:
            raise ProtocolError("Empty audio payload")
    elif kind == "ack":
        if size != 0 or type(header.get("ok")) is not bool:
            raise ProtocolError("Invalid acknowledgement")
    else:
        raise ProtocolError("Unknown message type")


def encode_frame(header, payload=b""):
    validate_header(header)
    if header["size"] != len(payload):
        raise ProtocolError("Payload length does not match header")
    encoded = json.dumps(header, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_HEADER_BYTES:
        raise ProtocolError("Header too large")
    return struct.pack("!I", len(encoded)) + encoded + payload


def read_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(min(size - len(data), 65536))
        if not chunk:
            raise EOFError("Connection closed during transfer")
        data.extend(chunk)
    return bytes(data)


def receive_frame(sock):
    size = struct.unpack("!I", read_exact(sock, 4))[0]
    if not 0 < size <= MAX_HEADER_BYTES:
        raise ProtocolError("Header length outside allowed range")
    try:
        header = json.loads(read_exact(sock, size).decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ProtocolError("Invalid JSON header") from exc
    validate_header(header)
    return header, read_exact(sock, header["size"])


def make_wav(pcm):
    if len(pcm) % 2 or not 0 < len(pcm) <= MAX_FRAMES * 2:
        raise ProtocolError("Recording must contain nonempty 16-bit audio, no longer than 30 seconds")
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm)
    return output.getvalue()


def wav_pcm(data):
    if not 0 < len(data) <= MAX_AUDIO_BYTES:
        raise ProtocolError("Audio file too large or empty")
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            frames = wav.getnframes()
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (1, 2, SAMPLE_RATE, "NONE"):
                raise ProtocolError("Expected mono 16-bit PCM WAV at 44100 Hz")
            if not 0 < frames <= MAX_FRAMES:
                raise ProtocolError("Recording exceeds the 30-second limit or is empty")
            pcm = wav.readframes(frames)
            if len(pcm) != frames * 2:
                raise ProtocolError("Truncated WAV data")
            return pcm
    except (wave.Error, EOFError, OSError) as exc:
        raise ProtocolError("Invalid WAV recording") from exc
