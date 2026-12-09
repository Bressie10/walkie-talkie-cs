"""CLI and single-threaded button state machine."""

import argparse
from datetime import datetime
from pathlib import Path
import queue
import sys
import threading

from .audio import Playback, Recorder
from .controller import Controller, list_ports
from .protocol import make_wav
from .transport import ConnectionManager


def log(message):
    print("[{}] {}".format(datetime.now().strftime("%H:%M:%S"), message), flush=True)


class VoiceApp:
    def __init__(self, recorder, network, controller, playback, recording_event, emit,
                 log=log):
        self.recorder, self.network = recorder, network
        self.controller, self.playback = controller, playback
        self.recording_event, self.emit, self.log = recording_event, emit, log
        self.recording = self.sending = self.a_down = False
        self.latest = None
        self.send_thread = None

    def idle_state(self):
        return "READY" if self.latest else "IDLE"

    def finish_recording(self):
        if not self.recording:
            return
        try:
            pcm = self.recorder.stop()
            self.latest = make_wav(pcm) if pcm else None
            if self.latest:
                self.log("Recording ready ({:.1f} seconds). Press B to send.".format(len(pcm) / 88200))
            else:
                self.log("Recording empty. Hold A to try again.")
        except Exception as exc:
            self.latest = None
            self.log("Could not finish recording: " + str(exc))
        finally:
            self.recording = False
            self.recording_event.clear()
            self.controller.set_state(self.idle_state())

    def _send(self, data):
        try:
            self.network.send_audio(data)
        except Exception as exc:
            self.emit(("SEND_FAILED", str(exc)))
        else:
            self.emit(("SEND_OK", None))

    def handle(self, event):
        name, detail = event if isinstance(event, tuple) else (event, None)
        if name == "A_DOWN":
            if self.a_down:
                return
            self.a_down = True
            if self.sending:
                self.log("Sending; release A and try again when it finishes.")
                return
            self.latest = None
            self.recording_event.set()
            try:
                self.recorder.start()
            except Exception as exc:
                self.recording_event.clear()
                self.controller.set_state("ERROR")
                self.log("Microphone failed: {}. Check microphone permissions/device; release A and retry.".format(exc))
                return
            self.recording = True
            self.controller.set_state("RECORDING")
            self.log("Recording message… release A to stop (maximum 30 seconds).")
        elif name == "A_UP":
            self.a_down = False
            self.finish_recording()
        elif name == "LIMIT":
            if self.recording:
                self.log("30-second recording limit reached.")
                self.finish_recording()
        elif name == "B_DOWN":
            if self.recording or self.a_down or self.sending:
                self.log("Release A and wait for recording/sending to finish before pressing B.")
            elif self.latest is None:
                self.log("No recording yet. Hold A to record first.")
            else:
                self.sending = True
                self.controller.set_state("SENDING")
                self.log("Sending recording…")
                self.send_thread = threading.Thread(target=self._send, args=(self.latest,), daemon=True)
                self.send_thread.start()
        elif name in ("SEND_OK", "SEND_FAILED"):
            self.sending = False
            self.controller.set_state(self.idle_state() if name == "SEND_OK" else "ERROR")
            self.log("Message sent (receiver saved it)." if name == "SEND_OK" else "Send failed: " + detail)
        elif name == "RECEIVED":
            self.log("Message received and saved: " + str(detail))
            self.playback.enqueue(detail)
        elif name == "CONTROLLER_DISCONNECTED":
            self.a_down = False
            self.finish_recording()
            self.log("Controller disconnected; any recording is retained. Reconnect USB.")
        elif name == "CONTROLLER_CONNECTED":
            self.controller.set_state("SENDING" if self.sending else self.idle_state())
        elif name == "WARNING":
            self.log(detail)

    def close(self):
        try:
            self.recorder.stop()
        except Exception as exc:
            self.log("Audio shutdown: " + str(exc))
        self.recording_event.clear()
        self.network.close()
        self.controller.set_state("IDLE")
        self.controller.close()
        self.playback.close()
        if self.send_thread:
            self.send_thread.join(timeout=2)


def device_value(value):
    return int(value) if value.isdecimal() else value


def parser():
    result = argparse.ArgumentParser(description="Hold micro:bit A to record, release, then B to send over LAN.")
    result.add_argument("mode", nargs="?", choices=("host", "join"))
    result.add_argument("--peer", help="Host laptop's local IP address (join mode)")
    result.add_argument("--bind", default="0.0.0.0", help="Host listen address (default: all IPv4 interfaces)")
    result.add_argument("--port", type=int, default=8765)
    result.add_argument("--serial", default="auto", help="COM port or /dev/cu.*; default: auto-detect micro:bit")
    result.add_argument("--input-device", type=device_value, help="Audio input device index or name")
    result.add_argument("--output-device", type=device_value, help="Audio output device index or name")
    result.add_argument("--recordings", type=Path, default=Path("recordings"))
    result.add_argument("--list-ports", action="store_true")
    result.add_argument("--list-audio", action="store_true")
    return result


def main(argv=None):
    arguments = parser()
    args = arguments.parse_args(argv)
    if not 1 <= args.port <= 65535:
        arguments.error("--port must be between 1 and 65535")
    try:
        if args.list_ports:
            for port in list_ports():
                print("{}  {}".format(port.device, port.description))
        if args.list_audio:
            import sounddevice as sd
            try:
                devices = sd.query_devices()
            except sd.PortAudioError as exc:
                print("Could not list audio devices: " + str(exc), file=sys.stderr)
                return 1
            print(devices if devices else "No audio devices found. Check system sound settings and audio permissions.")
        if args.list_ports or args.list_audio:
            return 0
        if args.mode is None:
            arguments.error("choose host or join (or use --list-ports / --list-audio)")
        if args.mode == "join" and not args.peer:
            arguments.error("join requires --peer HOST_LOCAL_IP")
        # Fail before launching background threads if dependencies are missing.
        import serial  # noqa: F401
        import sounddevice  # noqa: F401
        events = queue.Queue()
        recording_event = threading.Event()
        recorder = Recorder(lambda: events.put("LIMIT"), lambda msg: events.put(("WARNING", msg)), args.input_device)
        controller = Controller(args.serial, events.put, log)
        playback = Playback(recording_event, log, args.output_device)
        network = ConnectionManager(args.mode, args.peer if args.mode == "join" else args.bind,
                                    args.port, args.recordings.resolve(),
                                    lambda path: events.put(("RECEIVED", path)), log)
        app = VoiceApp(recorder, network, controller, playback, recording_event, events.put)
        try:
            network.start()
            playback.start()
            controller.start()
            log("Hold A to record, release A to stop, press B to send. Ctrl+C quits.")
            while True:
                try:
                    event = events.get(timeout=0.2)
                except queue.Empty:
                    continue
                app.handle(event)
        except KeyboardInterrupt:
            log("Closing…")
        finally:
            app.close()
    except (ImportError, OSError, ValueError) as exc:
        print("Error: {}. See README.md for setup and device troubleshooting.".format(exc), file=sys.stderr)
        return 1
    return 0
