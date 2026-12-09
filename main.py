# Paste this entire file into the Python tab at makecode.microbit.org.
# No imports: MakeCode provides serial, input and basic automatically.
# Flash the same program to both boards. The laptop program stays the same.

serial.redirect_to_usb()
serial.set_baud_rate(BaudRate.BAUD_RATE115200)
basic.show_icon(IconNames.HAPPY, 0)


def on_data_received():
    message = serial.read_until(serial.delimiters(Delimiters.NEW_LINE))
    if message == "STATE IDLE":
        basic.show_icon(IconNames.HAPPY, 0)
    elif message == "STATE RECORDING":
        basic.show_icon(IconNames.DIAMOND, 0)
    elif message == "STATE READY":
        basic.show_icon(IconNames.YES, 0)
    elif message == "STATE SENDING":
        basic.show_arrow(ArrowNames.EAST, 0)
    elif message == "STATE ERROR":
        basic.show_icon(IconNames.NO, 0)


serial.on_data_received(serial.delimiters(Delimiters.NEW_LINE), on_data_received)

a_stable = False
a_candidate = False
b_stable = False
b_candidate = False
a_changed_at = input.running_time()
b_changed_at = input.running_time()
last_hello = input.running_time()
serial.write_line("HELLO 1")

# Check button levels: on_button_pressed fires after release and cannot tell
# the laptop when a hold begins. Require 25 ms of stability to reject bounce.
while True:
    now = input.running_time()
    a_pressed = input.button_is_pressed(Button.A)
    b_pressed = input.button_is_pressed(Button.B)

    if a_pressed != a_candidate:
        a_candidate = a_pressed
        a_changed_at = now
    if a_candidate != a_stable and now - a_changed_at >= 25:
        a_stable = a_candidate
        if a_stable:
            serial.write_line("A_DOWN")
        else:
            serial.write_line("A_UP")

    if b_pressed != b_candidate:
        b_candidate = b_pressed
        b_changed_at = now
    if b_candidate != b_stable and now - b_changed_at >= 25:
        b_stable = b_candidate
        if b_stable:
            serial.write_line("B_DOWN")

    # Greet again so the laptop can connect after the board has started.
    if now - last_hello >= 2000:
        serial.write_line("HELLO 1")
        last_hello = now
    basic.pause(10)

