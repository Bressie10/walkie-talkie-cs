"""Audio hardware is imported lazily so protocol tests need no audio device."""

import queue
import threading

from .protocol import MAX_FRAMES, SAMPLE_RATE, wav_pcm


class Recorder:
    def __init__(self, on_limit, on_error, device=None, stream_factory=None):
        self.on_limit, self.on_error = on_limit, on_error
        self.device, self.stream_factory = device, stream_factory
        self.lock = threading.Lock()
        self.stream = None
        self.active = False
        self.chunks = []
        self.frames = 0
        self.warned = False

    def _callback(self, data, frames, time_info, status):
        limit = error = False
        with self.lock:
            if not self.active:
                return
            take = min(frames, MAX_FRAMES - self.frames)
            if take:
                self.chunks.append(bytes(data)[:take * 2])
                self.frames += take
            if status and not self.warned:
                self.warned = True
                error = True
            if self.frames >= MAX_FRAMES:
                self.active = False
                limit = True
        if error:
            self.on_error("Audio input warning: " + str(status))
        if limit:
            self.on_limit()

    def start(self):
        if self.stream is not None:
            raise RuntimeError("Already recording")
        factory = self.stream_factory
        if factory is None:
            import sounddevice as sd
            factory = sd.RawInputStream
        with self.lock:
            self.chunks, self.frames, self.warned = [], 0, False
            self.active = True
        try:
            self.stream = factory(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                                  device=self.device, callback=self._callback)
            self.stream.start()
        except Exception:
            self.stop()
            raise

    def stop(self):
        with self.lock:
            self.active = False
        stream, self.stream = self.stream, None
        try:
            if stream is not None:
                try:
                    stream.stop()
                finally:
                    stream.close()
        finally:
            with self.lock:
                pcm = b"".join(self.chunks)
                self.chunks = []
        return pcm


class Playback:
    def __init__(self, recording_event, log=print, device=None):
        self.recording_event, self.log, self.device = recording_event, log, device
        self.queue = queue.Queue(maxsize=32)
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def enqueue(self, path):
        try:
            self.queue.put_nowait(path)
        except queue.Full:
            self.log("Playback queue full; recording is saved at " + str(path))

    def _wait_for_recording(self):
        while self.recording_event.is_set():
            if self.stop_event.wait(0.05):
                return False
        return not self.stop_event.is_set()

    def _run(self):
        while not self.stop_event.is_set():
            try:
                path = self.queue.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                if not self._wait_for_recording():
                    return
                pcm = wav_pcm(path.read_bytes())
                import sounddevice as sd
                self.log("Playing " + str(path))
                with sd.RawOutputStream(samplerate=SAMPLE_RATE, channels=1,
                                        dtype="int16", device=self.device) as stream:
                    for offset in range(0, len(pcm), 2048):
                        if not self._wait_for_recording():
                            stream.abort()
                            return
                        stream.write(pcm[offset:offset + 2048])
            except Exception as exc:
                self.log("Playback failed: {}. Saved recording: {}".format(exc, path))
            finally:
                self.queue.task_done()

    def close(self):
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=2)
