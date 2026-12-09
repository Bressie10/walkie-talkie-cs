# Micro:bit voice messenger

Two laptops exchange recorded voice messages over the same Wi-Fi or hotspot.
Each laptop has a micro:bit connected by USB as its button controller.
The **same firmware and laptop program** work at either end.

```text
Microphone → Windows laptop ←USB→ micro:bit (buttons)
                    ↕ Wi-Fi / LAN
Speaker    ← Mac laptop     ←USB→ micro:bit (buttons)
```

Audio is transferred through the laptops, as agreed, rather than through micro:bit
radio. The flowchart's radio group 210 is therefore unnecessary. This sends
recorded clips, rather than streaming a live call. Both laptops can send and receive.

## 1. Flash both micro:bits

Works with micro:bit V1 or V2; its built-in microphone/speaker are not used.

1. Connect the first board with a **data-capable** USB cable.
2. Open [MakeCode](https://makecode.microbit.org/) and create a new project.
3. Switch to the **Python** tab. Delete the starter code and paste the **entire**
   contents of `microbit/makecode.py`.
4. Choose **Download** and follow the connection prompts. Alternatively, copy the
   downloaded `.hex` onto the `MICROBIT` USB drive.
5. Repeat for the second board. Leave one board plugged into each laptop.
6. Close/disconnect the editor's serial console before starting the laptop app;
   only one program can own the serial port.

You should see a happy face. The MakeCode firmware sends button events to the
laptop app at 115200 baud. Hold A to record, release to stop, and press B to send.

MakeCode Python and MicroPython are [different environments](https://support.microbit.org/support/solutions/articles/19000111744-makecode-python-and-micropython).
Errors about missing `microbit`, `utime`, or `micropython` mean you pasted the
MicroPython code into MakeCode. Replace the whole program with `microbit/makecode.py`;
removing just the imports will not convert MicroPython APIs.
Do not copy a `.py` file directly onto the `MICROBIT` drive.

## 2. Install on each laptop

Copy this entire project folder to both laptops. Install Python **3.12 or 3.13**
from [python.org](https://www.python.org/downloads/). These are recommended for
available audio/NumPy wheels; newer Python versions may also work.

### Windows — PowerShell

```powershell
cd C:\path\to\walkie_talkie
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe walkie_talkie.py --list-ports
.\.venv\Scripts\python.exe walkie_talkie.py --list-audio
```

If you installed Python 3.12, substitute `py -3.12`. You do not need to activate
the virtual environment or change PowerShell execution policy.

### macOS — Terminal

```sh
cd /path/to/walkie_talkie
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python walkie_talkie.py --list-ports
.venv/bin/python walkie_talkie.py --list-audio
```

Use `python3.12` if that is the version installed. `sounddevice`'s pip package
provides PortAudio on [Windows and macOS](https://python-sounddevice.readthedocs.io/en/latest/installation.html).
USB port discovery uses [pySerial](https://pyserial.readthedocs.io/en/stable/tools.html).

## 3. Connect the laptops

Connect both to the same Wi-Fi or personal hotspot. Either can be the host;
the commands below use the Windows laptop as host.

On Windows, run `ipconfig` and find the **IPv4 Address** of the active Wi-Fi
adapter, for example `192.168.1.23`. On macOS, the equivalent address is shown
in **System Settings → Wi-Fi → Details → TCP/IP**.
Use the actual address, not the example or `127.0.0.1`.

**Windows host:**

```powershell
.\.venv\Scripts\python.exe walkie_talkie.py host
```

**Mac joins Windows:**

```sh
.venv/bin/python walkie_talkie.py join --peer 192.168.1.23
```

You should see **Connected to ...** on both. The host listens on TCP port 8765.
If Windows asks, allow Python on the **private** network. If the Mac is the host,
allow incoming connections for Python in its firewall settings. This app is for
a trusted local network: it has no authentication or encryption, and recordings
are saved unencrypted. Do not expose port 8765 to the internet.

If the Wi-Fi blocks devices from reaching each other (common on school/guest
networks), use a personal hotspot or another network that allows peer connections.
Do not use a router's public IP or configure port forwarding.

To reverse roles, use `host` on the Mac and `join --peer MAC_LOCAL_IP` on Windows.
There must be exactly **one host and one joiner**.

## 4. Record and send

1. **Hold A** on either board. Its LEDs show a diamond and the terminal prints
   `Recording message…`. Speak into that **laptop's microphone** (or selected USB mic).
2. **Release A**. LEDs show a tick; the terminal says the recording is ready.
3. **Press B**. An arrow means sending. The receiving laptop saves a WAV file
   in `recordings/` and plays it through its selected output device.
4. The sender prints **Message sent (receiver saved it)** after the save acknowledgement.
   This confirms saving, not that playback succeeded or someone heard it.
5. Repeat in either direction. Press **Ctrl+C** on each laptop to quit.

Recordings are mono, 16-bit PCM at 44,100 Hz, up to 30 seconds (~2.65 MB).
At the limit recording stops automatically; release A before sending or recording
again. B before a recording, or during recording/sending, is ignored with a message.
Starting a new recording replaces the previous unsent clip. Pressing B again
resends the current clip. Outgoing clips are retained in memory until replaced
or the app exits; received clips remain on disk until you delete them.

Incoming messages queue while you record, and playback pauses between short audio
blocks if you begin recording during playback. Headphones help prevent your mic
from capturing the other laptop's speaker. One outbound send runs at a time per
laptop; simultaneous sends from both laptops are supported. Up to 32 clips await
playback; further clips are still saved, with their location printed.

Connection attempts resume automatically after a network interruption, but audio
is **never resent automatically**. Press B after reconnection to retry. If the
receiver saved the clip but its acknowledgement was lost, retrying can produce a
duplicate saved message. The app says delivery is uncertain in this case.

### LED symbols

| Symbol | Meaning |
| --- | --- |
| Happy face | Idle / no recording yet |
| Diamond | Recording |
| Tick | Recording ready (also after sending) |
| Right arrow | Sending / awaiting save acknowledgement |
| Cross | Microphone or send failure; check laptop terminal |

The micro:bit cannot record by itself: keep the laptop app running.

## Device selection and troubleshooting

Automatic USB discovery selects a single detected micro:bit. If discovery is
ambiguous or finds none, list ports and set one explicitly:

```powershell
.\.venv\Scripts\python.exe walkie_talkie.py host --serial COM3
```

```sh
.venv/bin/python walkie_talkie.py join --peer 192.168.1.23 --serial /dev/cu.usbmodem12302
```

Replace those ports with the values from `--list-ports`. Use a `/dev/cu.*` port on
macOS. Ensure you flashed the firmware, used a data cable, and closed other serial
apps/editors. Reconnecting USB resumes controller discovery. A disconnect during
recording stops and retains that recording.

Use the indices or names from `--list-audio` to override the default mic/speaker:

```sh
.venv/bin/python walkie_talkie.py join --peer 192.168.1.23 --input-device 1 --output-device 3
```

Only choose devices with input/output channels respectively. Audio devices must
support mono 44,100 Hz at the selected interface; use a different device if the app
reports an unsupported format. On macOS, allow microphone access for the launching
Terminal/IDE or Python app under **Privacy & Security → Microphone** and restart the
app afterward. On Windows, enable microphone access for desktop apps under
**Privacy & security → Microphone**. Select the intended input in system sound
settings too. Playback failures leave the WAV on disk for manual playback.

Other options:

```text
--port 9000                 Use the same alternative TCP port on both laptops
--bind 192.168.1.23         Host: listen on only this local IPv4 interface
--recordings /path/to/folder  Change the received-recording folder
--help                     Show all options
```

If connection fails, check host IP, host process, matching ports, firewall rules,
and Wi-Fi isolation. A changed hotspot/Wi-Fi IP requires restarting the joiner with
the new `--peer` address. If saving fails, check disk space and folder permissions.
The app validates file size, WAV format, and completeness before saving/playing.
Partial or invalid transfers are not played.

## Tests

Tests use the standard library and simulated hardware; dependency installation
is not required to run them:

```sh
python3 -m unittest discover -s tests -v
```

On Windows use `py -3.13 -m unittest discover -s tests -v`.
Tests cover recording and button state, exact duration limits, port selection,
playback deferral, fragmented TCP frames, WAV validation, acknowledgements,
duplicate frames, saving failures, interrupted transfers, and a real two-process
bidirectional TCP exchange on loopback. Loopback sockets must be allowed in the
test environment.

### Physical acceptance checklist

- Flash both boards; check A/release/B and LEDs on each laptop.
- Confirm the microphone records speech and the peer saves/plays it in both directions.
- Hold A for over 30 seconds; verify stop, release, and send behavior.
- Press B without recording, during recording, and during sending.
- Record locally while receiving; verify playback waits until recording finishes.
- Unplug/replug USB during recording; verify capture stops, clip is retained,
  and controls reconnect.
- Interrupt Wi-Fi during a send; verify no partial recording plays and B can
  retry the retained recording after reconnection.
- Deny microphone access or choose an unavailable output device; verify a helpful
  error and that received files survive playback failure.

Physical micro:bits, Windows audio, macOS audio/permissions, and cross-laptop Wi-Fi
require these manual checks; simulated tests cannot establish hardware operation.
