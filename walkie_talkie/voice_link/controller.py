"""USB serial discovery and a reconnecting micro:bit button controller."""

import threading

BUTTON_EVENTS = {"A_DOWN", "A_UP", "B_DOWN"}
STATES = {"IDLE", "RECORDING", "READY", "SENDING", "ERROR"}


def list_ports():
    from serial.tools.list_ports import comports
    return sorted(comports(), key=lambda p: p.device)


def select_port(requested, ports):
    if requested != "auto":
        return requested
    candidates = [p for p in ports if p.vid == 0x0D28 or "micro:bit" in (p.description or "").lower()
                  or "mbed" in (p.description or "").lower()]
    if len(candidates) != 1:
        raise ValueError("Found {} micro:bit serial ports; use --list-ports and --serial PORT".format(len(candidates)))
    return candidates[0].device


class Controller:
    def __init__(self, port, emit, log=print):
        self.port, self.emit, self.log = port, emit, log
        self.state = "IDLE"
        self.lock = threading.Lock()
        self.serial = None
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def set_state(self, state):
        if state not in STATES:
            raise ValueError("Unknown controller state")
        with self.lock:
            self.state = state
            self._write_state()

    def _write_state(self):
        if self.serial is not None:
            try:
                self.serial.write(("STATE " + self.state + "\n").encode("ascii"))
            except OSError:
                # The read loop will report disconnection and reopen the port.
                pass

    def _run(self):
        import serial
        previous_error = None
        while not self.stop_event.is_set():
            connection = None
            connected = False
            try:
                port = select_port(self.port, list_ports())
                connection = serial.Serial(port, baudrate=115200, timeout=0.2, write_timeout=1)
                with self.lock:
                    self.serial = connection
                    self._write_state()
                previous_error = None
                connected = True
                self.log("Controller connected: " + port)
                self.emit("CONTROLLER_CONNECTED")
                buffer = bytearray()
                while not self.stop_event.is_set():
                    buffer.extend(connection.read(64))
                    if len(buffer) > 1024:
                        buffer.clear()
                        continue
                    while b"\n" in buffer:
                        raw, _, remaining = buffer.partition(b"\n")
                        buffer = bytearray(remaining)
                        line = raw.decode("ascii", errors="replace").strip()
                        if line in BUTTON_EVENTS:
                            self.emit(line)
                        elif line == "HELLO 1":
                            with self.lock:
                                self._write_state()
            except (OSError, ValueError, serial.SerialException) as exc:
                if str(exc) != previous_error and not self.stop_event.is_set():
                    self.log("Controller: {}. Reconnect USB or check --serial.".format(exc))
                    previous_error = str(exc)
            finally:
                with self.lock:
                    self.serial = None
                if connection is not None:
                    connection.close()
                if connected:
                    self.emit("CONTROLLER_DISCONNECTED")
            self.stop_event.wait(2)

    def close(self):
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=3)
