import hashlib
import errno
import multiprocessing
from pathlib import Path
import queue
import socket
import tempfile
import threading
import unittest
from unittest.mock import Mock

from voice_link.protocol import ProtocolError, encode_frame, make_wav, receive_frame
from voice_link.transport import ConnectionManager, Peer


def run_peer(peer, errors):
    try:
        peer.run()
    except (OSError, EOFError, ProtocolError) as exc:
        errors.append(exc)


def client_process(port, directory, result):
    """Independent laptop process for the real TCP integration test."""
    peer = None
    try:
        received = queue.Queue()
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        peer = Peer(sock, directory, received.put, ack_timeout=5)
        thread = threading.Thread(target=run_peer, args=(peer, []), daemon=True)
        thread.start()
        peer.send_audio(make_wav(b"\x02\x00" * 2000))
        path = received.get(timeout=5)
        result.put(("ok", hashlib.sha256(path.read_bytes()).hexdigest()))
    except Exception as exc:
        result.put(("error", repr(exc)))
    finally:
        if peer:
            peer.close()


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.peers = []
        self.threads = []
        self.errors = []

    def start_peer(self, sock, directory, received):
        peer = Peer(sock, directory, received, Mock(), ack_timeout=1)
        self.peers.append(peer)
        thread = threading.Thread(target=run_peer, args=(peer, self.errors), daemon=True)
        self.threads.append(thread)
        thread.start()
        return peer

    def tearDown(self):
        for peer in self.peers:
            peer.close()
        for thread in self.threads:
            thread.join(timeout=2)
        self.assertTrue(all(not thread.is_alive() for thread in self.threads))

    def test_bidirectional_delivery_saved_before_success(self):
        left, right = socket.socketpair()
        incoming_a, incoming_b = queue.Queue(), queue.Queue()
        a = self.start_peer(left, Path(self.temp.name) / "a", incoming_a.put)
        b = self.start_peer(right, Path(self.temp.name) / "b", incoming_b.put)
        first, second = make_wav(b"\x00\x00" * 300), make_wav(b"\x01\x00" * 600)
        a.send_audio(first)
        self.assertEqual(incoming_b.get(timeout=2).read_bytes(), first)
        b.send_audio(second)
        self.assertEqual(incoming_a.get(timeout=2).read_bytes(), second)
        self.assertEqual(list(Path(self.temp.name).rglob("*.part")), [])

    def test_duplicate_is_acknowledged_but_not_played_twice(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        left.settimeout(2)
        received = queue.Queue()
        self.start_peer(right, self.temp.name, received.put)
        payload = make_wav(b"\x00\x00" * 100)
        frame = encode_frame({"type": "audio", "id": "a" * 32, "size": len(payload)}, payload)
        left.sendall(frame)
        self.assertTrue(receive_frame(left)[0]["ok"])
        received.get(timeout=2)
        left.sendall(frame)
        self.assertTrue(receive_frame(left)[0]["ok"])
        self.assertTrue(received.empty())
        self.assertEqual(len(list(Path(self.temp.name).glob("*.wav"))), 1)

    def test_invalid_audio_rejected_with_no_file(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        left.settimeout(2)
        self.start_peer(right, self.temp.name, Mock())
        payload = b"not audio"
        left.sendall(encode_frame({"type": "audio", "id": "b" * 32, "size": len(payload)}, payload))
        self.assertFalse(receive_frame(left)[0]["ok"])
        self.assertEqual(list(Path(self.temp.name).iterdir()), [])

    def test_save_failure_never_reports_success(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        left.settimeout(2)
        callback = Mock()
        peer = self.start_peer(right, self.temp.name, callback)
        peer._store = Mock(side_effect=OSError("disk full"))
        payload = make_wav(b"\x00\x00")
        left.sendall(encode_frame({"type": "audio", "id": "b" * 32, "size": len(payload)}, payload))
        self.assertFalse(receive_frame(left)[0]["ok"])
        callback.assert_not_called()

    def test_interrupted_transfer_never_saves_or_plays(self):
        left, right = socket.socketpair()
        callback = Mock()
        self.start_peer(right, self.temp.name, callback)
        payload = make_wav(b"\x00\x00" * 100)
        frame = encode_frame({"type": "audio", "id": "c" * 32, "size": len(payload)}, payload)
        left.sendall(frame[:-20])
        left.close()
        self.threads[-1].join(timeout=2)
        self.assertFalse(self.threads[-1].is_alive())
        self.assertEqual(list(Path(self.temp.name).iterdir()), [])
        callback.assert_not_called()

    def test_missing_ack_has_bounded_wait(self):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        peer = Peer(left, self.temp.name, Mock(), ack_timeout=0.1)
        self.peers.append(peer)
        with self.assertRaises(TimeoutError):
            peer.send_audio(make_wav(b"\x00\x00"))
        self.assertEqual(peer.pending, {})

    def test_disconnect_does_not_overwrite_received_ack(self):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        peer = Peer(left, self.temp.name, Mock())
        self.peers.append(peer)
        acknowledged, waiting = threading.Event(), threading.Event()
        acknowledged.set()
        success, unresolved = {}, {}
        peer.pending = {"a": (acknowledged, success), "b": (waiting, unresolved)}
        peer.close()
        self.assertEqual(success, {})
        self.assertIn("error", unresolved)
        self.assertTrue(waiting.is_set())

    def test_idle_socket_stays_connected(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        peer = self.start_peer(right, self.temp.name, Mock())
        peer.sock.settimeout(0.05)
        self.assertFalse(peer.closed.wait(0.15))

    def test_disconnected_manager_reports_actionable_error(self):
        manager = ConnectionManager("join", "127.0.0.1", 8765, self.temp.name, Mock())
        with self.assertRaisesRegex(ConnectionError, "No peer connected"):
            manager.send_audio(make_wav(b"\x00\x00"))
        manager.close()

    def test_two_process_tcp_round_trip(self):
        context = multiprocessing.get_context("spawn")
        results = context.Queue()
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(listener.close)
        try:
            listener.bind(("127.0.0.1", 0))
        except OSError as exc:
            if exc.errno in (errno.EPERM, errno.EACCES):
                results.close()
                self.skipTest("Sandbox does not permit a local TCP listener: " + str(exc))
            raise
        listener.listen(1)
        listener.settimeout(8)
        process = context.Process(target=client_process,
                                  args=(listener.getsockname()[1], str(Path(self.temp.name) / "client"), results))
        process.start()
        try:
            sock, _ = listener.accept()
            received = queue.Queue()
            host = self.start_peer(sock, Path(self.temp.name) / "host", received.put)
            payload = make_wav(b"\x01\x00" * 1000)
            host.send_audio(payload)
            self.assertEqual(received.get(timeout=5).read_bytes(), make_wav(b"\x02\x00" * 2000))
            self.assertEqual(results.get(timeout=5), ("ok", hashlib.sha256(payload).hexdigest()))
            process.join(timeout=5)
            self.assertEqual(process.exitcode, 0)
        finally:
            if process.is_alive():
                process.terminate()
                process.join(timeout=3)
            results.close()
            results.join_thread()


if __name__ == "__main__":
    unittest.main()
