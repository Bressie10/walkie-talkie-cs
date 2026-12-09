serial.onDataReceived(serial.delimiters(Delimiters.NewLine), function () {
    message = serial.readUntil(serial.delimiters(Delimiters.NewLine))
    if (message == "STATE IDLE") {
        basic.showIcon(IconNames.Happy, 0)
    } else if (message == "STATE RECORDING") {
        basic.showIcon(IconNames.Diamond, 0)
    } else if (message == "STATE READY") {
        basic.showIcon(IconNames.Yes, 0)
    } else if (message == "STATE SENDING") {
        basic.showArrow(ArrowNames.East, 0)
    } else if (message == "STATE ERROR") {
        basic.showIcon(IconNames.No, 0)
    }
})
let message = ""
let b_stable = false
let b_candidate = false
let a_stable = false
let a_candidate = false
let now: number;
let a_pressed: boolean;
let b_pressed: boolean;
// Paste this entire file into the Python tab at makecode.microbit.org.
// No imports: MakeCode provides serial, input and basic automatically.
// Flash the same program to both boards. The laptop program stays the same.
serial.redirectToUSB()
serial.setBaudRate(BaudRate.BaudRate115200)
basic.showIcon(IconNames.Happy, 0)
let a_changed_at = input.runningTime()
let b_changed_at = input.runningTime()
let last_hello = input.runningTime()
serial.writeLine("HELLO 1")
// Check button levels: on_button_pressed fires after release and cannot tell
// the laptop when a hold begins. Require 25 ms of stability to reject bounce.
while (true) {
    now = input.runningTime()
    a_pressed = input.buttonIsPressed(Button.A)
    b_pressed = input.buttonIsPressed(Button.B)
    if (a_pressed != a_candidate) {
        a_candidate = a_pressed
        a_changed_at = now
    }
    if (a_candidate != a_stable && now - a_changed_at >= 25) {
        a_stable = a_candidate
        if (a_stable) {
            serial.writeLine("A_DOWN")
        } else {
            serial.writeLine("A_UP")
        }
    }
    if (b_pressed != b_candidate) {
        b_candidate = b_pressed
        b_changed_at = now
    }
    if (b_candidate != b_stable && now - b_changed_at >= 25) {
        b_stable = b_candidate
        if (b_stable) {
            serial.writeLine("B_DOWN")
        }
    }
    // Greet again so the laptop can connect after the board has started.
    if (now - last_hello >= 2000) {
        serial.writeLine("HELLO 1")
        last_hello = now
    }
    basic.pause(10)
}
