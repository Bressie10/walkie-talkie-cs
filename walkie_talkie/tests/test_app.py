from pathlib import Path
import queue
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from voice_link.app import VoiceApp
from voice_link.audio import Playback, Recorder
from voice_link.controller import select_port
from voice_link.protocol import MAX_FRAMES, make_wav, wav_pcm


class StateTests(unittest.TestCase):
    def setUp(self):
        self.recorder, self.network, self.controller, self.playback = Mock(), Mock(), Mock(), Mock()
        self.recorder.stop.return_value = b"\x00\x00" * 100
        self.events = queue.Queue()
        self.recording = threading.Event()
        self.app = VoiceApp(self.recorder, self.network, self.controller, self.playback,
                            self.recording, self.events.put, Mock())

    def test_hold_release_send_and_resend(self):
        self.app.handle("B_DOWN")
        self.network.send_audio.assert_not_called()
        self.app.handle("A_DOWN")
        self.app.handle("A_DOWN")
        self.recorder.start.assert_called_once()
        self.assertTrue(self.recording.is_set())
        self.app.handle("B_DOWN")
        self.network.send_audio.assert_not_called()
        self.app.handle("A_UP")
        self.assertFalse(self.recording.is_set())
        self.assertEqual(wav_pcm(self.app.latest), self.recorder.stop.return_value)
        for _ in range(2):
            self.app.handle("B_DOWN")
            self.app.send_thread.join(timeout=2)
            self.assertTrue(self.app.sending)
            self.app.handle(self.events.get(timeout=2))
            self.assertFalse(self.app.sending)
        self.assertEqual(self.network.send_audio.call_count, 2)

    def test_send_failure_retains_audio_and_ignores_buttons_during_send(self):
        self.app.latest = make_wav(b"\x00\x00")
        retained = self.app.latest
        self.network.send_audio.side_effect = ConnectionError("offline")
        self.app.handle("B_DOWN")
        self.app.handle("B_DOWN")
        self.app.handle("A_DOWN")
        self.recorder.start.assert_not_called()
        self.app.send_thread.join(timeout=2)
        self.app.handle(self.events.get(timeout=2))
        self.assertIs(self.app.latest, retained)
        self.controller.set_state.assert_called_with("ERROR")

    def test_limit_requires_release_and_does_not_restart_held_a(self):
        self.app.handle("A_DOWN")
        self.app.handle("LIMIT")
        self.assertFalse(self.app.recording)
        self.app.handle("A_DOWN")
        self.app.handle("B_DOWN")
        self.recorder.start.assert_called_once()
        self.network.send_audio.assert_not_called()
        self.app.handle("A_UP")
        self.app.handle("B_DOWN")
        self.app.send_thread.join(timeout=2)
        self.app.handle(self.events.get(timeout=2))
        self.network.send_audio.assert_called_once()

    def test_usb_disconnect_finishes_recording(self):
        self.app.handle("A_DOWN")
        self.app.handle("CONTROLLER_DISCONNECTED")
        self.assertFalse(self.app.recording)
        self.assertFalse(self.app.a_down)
        self.assertIsNotNone(self.app.latest)

    def test_mic_failure_and_empty_clip(self):
        self.recorder.start.side_effect = RuntimeError("permission denied")
        self.app.handle("A_DOWN")
        self.assertFalse(self.app.recording)
        self.assertFalse(self.recording.is_set())
        self.controller.set_state.assert_called_with("ERROR")
        self.app.handle("A_UP")
        self.recorder.start.side_effect = None
        self.recorder.stop.return_value = b""
        self.app.handle("A_DOWN")
        self.app.handle("A_UP")
        self.assertIsNone(self.app.latest)

    def test_received_audio_is_queued_even_while_recording(self):
        self.app.handle("A_DOWN")
        self.app.handle(("RECEIVED", Path("received.wav")))
        self.playback.enqueue.assert_called_once_with(Path("received.wav"))
        self.assertTrue(self.recording.is_set())


class RecorderTests(unittest.TestCase):
    def test_exact_limit_and_stream_cleanup(self):
        stream = Mock()
        limit, warning = Mock(), Mock()
        recorder = Recorder(limit, warning, stream_factory=Mock(return_value=stream))
        recorder.start()
        recorder._callback(b"\x00\x00" * (MAX_FRAMES - 1), MAX_FRAMES - 1, None, False)
        recorder._callback(b"\x01\x00" * 100, 100, None, False)
        recorder._callback(b"\xff\xff", 1, None, False)
        limit.assert_called_once_with()
        pcm = recorder.stop()
        self.assertEqual(len(pcm), MAX_FRAMES * 2)
        self.assertEqual(pcm[-2:], b"\x01\x00")
        stream.stop.assert_called_once()
        stream.close.assert_called_once()

    def test_start_failure_closes_stream(self):
        stream = Mock()
        stream.start.side_effect = RuntimeError("bad microphone")
        recorder = Recorder(Mock(), Mock(), stream_factory=Mock(return_value=stream))
        with self.assertRaises(RuntimeError):
            recorder.start()
        self.assertFalse(recorder.active)
        self.assertIsNone(recorder.stream)
        stream.close.assert_called_once()

    def test_playback_waits_for_recording(self):
        recording = threading.Event()
        recording.set()
        playback = Playback(recording, Mock())
        finished = threading.Event()
        thread = threading.Thread(target=lambda: (playback._wait_for_recording(), finished.set()))
        thread.start()
        self.assertFalse(finished.wait(0.1))
        recording.clear()
        self.assertTrue(finished.wait(1))
        thread.join(timeout=1)


class PortTests(unittest.TestCase):
    def test_automatic_selection_requires_one_board(self):
        board = SimpleNamespace(vid=0x0D28, description="USB", device="COM3")
        unrelated = SimpleNamespace(vid=123, description="Other", device="COM4")
        self.assertEqual(select_port("auto", [board, unrelated]), "COM3")
        self.assertEqual(select_port("COM9", []), "COM9")
        for ports in [[], [board, board]]:
            with self.assertRaises(ValueError):
                select_port("auto", ports)


if __name__ == "__main__":
    unittest.main()
