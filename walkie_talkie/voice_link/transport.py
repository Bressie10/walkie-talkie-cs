"""A bidirectional connection with acknowledgement after durable file creation."""

import os
from pathlib import Path
import select
import socket
import threading
import uuid

from .protocol import ProtocolError, encode_frame, receive_frame, wav_pcm


class Peer:
    def __init__(self, sock, directory, on_received, log=print, ack_timeout=15):
        self.sock = sock
        # Also bound a stalled peer in the middle of a frame.
        self.sock.settimeout(10)
        self.directory = Path(directory)
        self.on_received = on_received
        self.log = log
        self.ack_timeout = ack_timeout
        self.closed = threading.Event()
        self.write_lock = threading.Lock()
        self.pending_lock = threading.Lock()
        self.pending = {}
        self.seen = set()

    def close(self):
        self.closed.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
        with self.pending_lock:
            for event, result in self.pending.values():
                if not event.is_set():
                    result["error"] = "Connection lost; delivery is uncertain. Press B to retry."
                    event.set()

    def write(self, header, payload=b""):
        frame = encode_frame(header, payload)
        with self.write_lock:
            if self.closed.is_set():
                raise ConnectionError("Peer disconnected")
            self.sock.sendall(frame)

    def send_audio(self, data):
        wav_pcm(data)
        message_id = uuid.uuid4().hex
        event, result = threading.Event(), {}
        with self.pending_lock:
            self.pending[message_id] = (event, result)
        try:
            self.write({"type": "audio", "id": message_id, "size": len(data)}, data)
            if not event.wait(self.ack_timeout):
                raise TimeoutError("No save acknowledgement; delivery is uncertain. Press B to retry.")
            if result.get("error"):
                raise ConnectionError(result["error"])
            return message_id
        except OSError:
            self.close()
            raise
        finally:
            with self.pending_lock:
                self.pending.pop(message_id, None)

    def _store(self, message_id, data):
        wav_pcm(data)
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / ("received_" + message_id + ".wav")
        temporary = path.with_suffix(".part")
        try:
            with temporary.open("wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
        return path

    def run(self):
        try:
            while not self.closed.is_set():
                try:
                    readable, _, _ = select.select([self.sock], [], [], 0.5)
                except (OSError, ValueError):
                    if self.closed.is_set():
                        break
                    raise
                if not readable:
                    continue
                header, data = receive_frame(self.sock)
                message_id = header["id"]
                if header["type"] == "ack":
                    with self.pending_lock:
                        pending = self.pending.get(message_id)
                        if pending:
                            event, result = pending
                            if not header["ok"]:
                                result["error"] = "Receiver could not validate or save the recording"
                            event.set()
                    continue
                if message_id in self.seen:
                    self.write({"type": "ack", "id": message_id, "size": 0, "ok": True})
                    continue
                try:
                    path = self._store(message_id, data)
                except (OSError, ProtocolError) as exc:
                    self.log("Incoming recording rejected: " + str(exc))
                    self.write({"type": "ack", "id": message_id, "size": 0, "ok": False})
                    continue
                # Bound duplicate tracking for long-lived sessions.
                if len(self.seen) >= 1024:
                    self.seen.clear()
                self.seen.add(message_id)
                self.write({"type": "ack", "id": message_id, "size": 0, "ok": True})
                self.on_received(path)
        finally:
            self.close()


class ConnectionManager:
    def __init__(self, mode, address, port, directory, on_received, log=print):
        self.mode, self.address, self.port = mode, address, port
        self.directory, self.on_received, self.log = directory, on_received, log
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.peer = None
        self.listener = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        # Bind synchronously so startup failures are visible immediately.
        if self.mode == "host":
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind((self.address, self.port))
                listener.listen(1)
                listener.settimeout(1)
            except BaseException:
                listener.close()
                raise
            self.listener = listener
            self.log("Listening on {}:{}".format(self.address, self.port))
        self.thread.start()

    def _run(self):
        while not self.stop_event.is_set():
            peer = None
            try:
                if self.mode == "host":
                    try:
                        sock, remote = self.listener.accept()
                    except socket.timeout:
                        continue
                else:
                    sock = socket.create_connection((self.address, self.port), timeout=3)
                    remote = (self.address, self.port)
                peer = Peer(sock, self.directory, self.on_received, self.log)
                with self.lock:
                    if self.stop_event.is_set():
                        peer.close()
                        break
                    self.peer = peer
                self.log("Connected to {}:{}".format(*remote))
                peer.run()
            except (OSError, EOFError, ProtocolError, ConnectionError) as exc:
                if not self.stop_event.is_set():
                    self.log("Network: {}. Waiting for connection; recordings are retained.".format(exc))
            finally:
                if peer:
                    peer.close()
                with self.lock:
                    self.peer = None
            self.stop_event.wait(2)

    def send_audio(self, data):
        with self.lock:
            peer = self.peer
        if peer is None or peer.closed.is_set():
            raise ConnectionError("No peer connected. Check host IP, Wi-Fi and firewall, then press B again.")
        return peer.send_audio(data)

    def close(self):
        self.stop_event.set()
        with self.lock:
            if self.peer:
                self.peer.close()
        if self.listener:
            self.listener.close()
        if self.thread.is_alive():
            self.thread.join(timeout=4)
