"""Run the actual board program with a simulated clock, buttons and USB UART."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


class SimulationFinished(Exception):
    pass


class FirmwareTests(unittest.TestCase):
    def test_makecode_hold_release_send_and_display_feedback(self):
        clock = [0]
        writes, displays, handlers = [], [], []
        states = ["STATE IDLE", "STATE RECORDING", "STATE READY", "STATE SENDING", "STATE ERROR", "STATE UNKNOWN"]
        current_message = [""]

        def pause(milliseconds):
            clock[0] += milliseconds
            if states:
                current_message[0] = states.pop(0)
                handlers[0]()
            if clock[0] > 2100:
                raise SimulationFinished()

        def pressed(button):
            if button == "A":
                return 10 <= clock[0] < 20 or 30 <= clock[0] < 100
            return 70 <= clock[0] < 130

        serial = SimpleNamespace(redirect_to_usb=Mock(), set_baud_rate=Mock(),
            write_line=writes.append, delimiters=lambda value: value,
            on_data_received=lambda delimiter, handler: handlers.append(handler),
            read_until=lambda delimiter: current_message[0])
        api = {
            "serial": serial,
            "basic": SimpleNamespace(pause=pause,
                show_icon=lambda image, interval: displays.append(image),
                show_arrow=lambda arrow, interval: displays.append(arrow)),
            "input": SimpleNamespace(running_time=lambda: clock[0], button_is_pressed=pressed),
            "Button": SimpleNamespace(A="A", B="B"),
            "BaudRate": SimpleNamespace(BAUD_RATE115200=115200),
            "Delimiters": SimpleNamespace(NEW_LINE="\n"),
            "IconNames": SimpleNamespace(HAPPY="happy", DIAMOND="diamond", YES="tick", NO="cross"),
            "ArrowNames": SimpleNamespace(EAST="arrow"),
        }
        firmware = Path(__file__).resolve().parents[1] / "microbit" / "makecode.py"
        with self.assertRaises(SimulationFinished):
            exec(compile(firmware.read_text(), str(firmware), "exec"), api)
        self.assertEqual(writes, ["HELLO 1", "A_DOWN", "B_DOWN", "A_UP", "HELLO 1"])
        self.assertEqual(displays, ["happy", "happy", "diamond", "tick", "arrow", "cross"])
        serial.redirect_to_usb.assert_called_once_with()
        serial.set_baud_rate.assert_called_once_with(115200)

if __name__ == "__main__":
    unittest.main()
