"""CS 350 thermostat prototype: Raspberry Pi 4B or software simulation.

Run: python Thermostat.py --test
     python Thermostat.py --simulate --log trace.json
     python Thermostat.py --hardware
Hardware mode requires gpiozero, pyserial, adafruit-blinka,
adafruit-circuitpython-ahtx0 and adafruit-circuitpython-charlcd.
BCM pin defaults, baud rate and CSV format must be verified against the lab guide.
This prototype controls indicator LEDs only, not a mains HVAC system.
"""
from __future__ import annotations

import argparse
import json
import math
import queue
import time
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path


class Mode(str, Enum):
    OFF = 'OFF'
    HEAT = 'HEAT'
    COOL = 'COOL'


NEXT_MODE = {Mode.OFF: Mode.HEAT, Mode.HEAT: Mode.COOL, Mode.COOL: Mode.OFF}
MIN_SET, MAX_SET = 45, 90
BAUD = 115200
TELEMETRY_SECONDS = 30


def fahrenheit(celsius: float) -> int:
    """Use the same rounded Fahrenheit value for display and control."""
    if not math.isfinite(celsius) or not -40 <= celsius <= 85:
        raise ValueError('Temperature outside sensor range')
    return round(celsius * 9 / 5 + 32)


@dataclass
class Thermostat:
    mode: Mode = Mode.OFF
    setpoint: int = 72
    temperature: int | None = None

    def event(self, event: str) -> None:
        """Only the main loop mutates state; GPIO callbacks enqueue events."""
        if event == 'MODE':
            self.mode = NEXT_MODE[self.mode]
        elif event == 'UP':
            self.setpoint = min(MAX_SET, self.setpoint + 1)
        elif event == 'DOWN':
            self.setpoint = max(MIN_SET, self.setpoint - 1)
        else:
            raise ValueError(f'Unknown event: {event}')

    def read_sensor(self, celsius: float) -> None:
        self.temperature = fahrenheit(celsius)

    def indicators(self) -> tuple[str, str]:
        """Return red/blue actions: OFF, SOLID or FADE (one LED at most)."""
        if self.temperature is None or self.mode is Mode.OFF:
            return 'OFF', 'OFF'
        if self.mode is Mode.HEAT:
            return ('FADE' if self.temperature < self.setpoint else 'SOLID'), 'OFF'
        return 'OFF', ('FADE' if self.temperature > self.setpoint else 'SOLID')

    def lcd_lines(self, now: datetime) -> tuple[str, str]:
        # 14 characters on first row; 13 or fewer on second row.
        first = now.strftime('%m/%d/%y %H:%M')
        temp = '--' if self.temperature is None else str(self.temperature)
        second = f'{self.mode.value} {temp}F/{self.setpoint}F'
        return first.ljust(16), second.ljust(16)

    def telemetry(self) -> bytes:
        """Newline-delimited ASCII: mode,current_F,setpoint_F; NA on failure."""
        temp = 'NA' if self.temperature is None else str(self.temperature)
        return f'{self.mode.value},{temp},{self.setpoint}\n'.encode('ascii')


def apply_indicator(led, action: str) -> None:
    """Update only on transition so the background pulse is not restarted."""
    led.off()
    if action == 'SOLID':
        led.on()
    elif action == 'FADE':
        led.pulse(fade_in_time=1, fade_out_time=1, background=True)


def hardware(args) -> None:
    import board
    import digitalio
    import adafruit_ahtx0
    import adafruit_character_lcd.character_lcd as character_lcd
    from gpiozero import Button, PWMLED
    import serial

    pins = [args.red, args.blue, args.mode_pin, args.up, args.down, *args.lcd_pins]
    if len(set(pins)) != len(pins) or set(pins) & {2, 3, 14, 15}:
        raise ValueError('Use distinct BCM pins; reserve I2C 2/3 and UART 14/15.')
    events = queue.SimpleQueue()
    machine = Thermostat()
    with ExitStack() as stack:
        i2c = board.I2C()
        stack.callback(i2c.deinit)
        sensor = adafruit_ahtx0.AHTx0(i2c)
        red = PWMLED(args.red, initial_value=0, frequency=60)
        stack.callback(red.close)
        blue = PWMLED(args.blue, initial_value=0, frequency=60)
        stack.callback(blue.close)
        # ExitStack runs these before close(), including after an exception.
        stack.callback(red.off)
        stack.callback(blue.off)
        for pin, event in zip((args.mode_pin, args.up, args.down), ('MODE', 'UP', 'DOWN')):
            button = Button(pin, pull_up=True, bounce_time=0.1)
            stack.callback(button.close)
            # Bind a zero-argument callback so GPIO Zero does not pass its device.
            def bind_event(name):
                def pressed():
                    events.put(name)
                return pressed
            button.when_pressed = bind_event(event)
        lcd_pins = []
        for pin in args.lcd_pins:
            io = digitalio.DigitalInOut(getattr(board, f'D{pin}'))
            stack.callback(io.deinit)
            lcd_pins.append(io)
        lcd = character_lcd.Character_LCD_Mono(*lcd_pins, 16, 2)
        stack.callback(lcd.clear)
        uart = stack.enter_context(serial.Serial(args.port, args.baud,
            bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE, timeout=1, write_timeout=1))
        next_read = next_send = time.monotonic()
        old_actions = old_display = None
        try:
            while True:
                now = time.monotonic()
                while True:
                    try:
                        machine.event(events.get_nowait())
                    except queue.Empty:
                        break
                if now >= next_read:
                    try:
                        machine.read_sensor(sensor.temperature)
                    except (OSError, RuntimeError, ValueError) as exc:
                        machine.temperature = None
                        print(f'Sensor error: {exc}')
                    next_read = now + 1
                actions = machine.indicators()
                if actions != old_actions:
                    # Turn the previous active channel off before activating another.
                    red.off(); blue.off()
                    apply_indicator(red, actions[0])
                    apply_indicator(blue, actions[1])
                    old_actions = actions
                display = '\n'.join(machine.lcd_lines(datetime.now()))
                if display != old_display:
                    lcd.message = display
                    old_display = display
                if now >= next_send:
                    uart.write(machine.telemetry())
                    print(machine.telemetry().decode().strip())
                    next_send = now + args.interval
                time.sleep(0.05)
        except KeyboardInterrupt:
            print('Stopping thermostat; releasing GPIO, LCD, I2C and UART.')


def simulate() -> list[dict]:
    """Deterministic 90-second scenario; all readings and button events are virtual."""
    machine = Thermostat()
    events = {5:'MODE', 12:'UP', 18:'DOWN', 36:'MODE', 43:'DOWN',
              48:'UP', 72:'MODE', 80:'MODE'}
    temperatures = {0:70, 25:72, 32:75, 58:72, 67:70, 85:72}
    base = datetime(2026, 12, 13, 20, 35)
    frames = []
    for second in range(90):
        if second in temperatures:
            machine.read_sensor((temperatures[second] - 32) * 5 / 9)
        event = events.get(second, '')
        if event:
            machine.event(event)
        frames.append(dict(t=second, event=event, mode=machine.mode.value,
            temperature=machine.temperature, setpoint=machine.setpoint,
            red=machine.indicators()[0], blue=machine.indicators()[1],
            lcd=machine.lcd_lines(base + timedelta(seconds=second)),
            uart=machine.telemetry().decode().strip() if second % 30 == 0 else ''))
    return frames


def self_test() -> None:
    machine = Thermostat()
    count = 0
    for mode in Mode:
        machine.mode = mode
        for temp in (70, 72, 74):
            machine.read_sensor((temp - 32) * 5 / 9)
            expected = ('OFF', 'OFF') if mode is Mode.OFF else (
                ('FADE' if temp < 72 else 'SOLID', 'OFF') if mode is Mode.HEAT
                else ('OFF', 'FADE' if temp > 72 else 'SOLID'))
            assert machine.indicators() == expected
            count += 1
    machine.mode = Mode.OFF
    for mode in (Mode.HEAT, Mode.COOL, Mode.OFF):
        machine.event('MODE'); assert machine.mode is mode; count += 1
    machine.event('UP'); assert machine.setpoint == 73; count += 1
    machine.event('DOWN'); assert machine.setpoint == 72; count += 1
    for _ in range(100): machine.event('UP')
    assert machine.setpoint == MAX_SET; count += 1
    for _ in range(100): machine.event('DOWN')
    assert machine.setpoint == MIN_SET; count += 1
    machine.setpoint = 72; machine.mode = Mode.HEAT; machine.temperature = None
    assert machine.indicators() == ('OFF', 'OFF') and b'NA' in machine.telemetry(); count += 1
    try: fahrenheit(float('nan'))
    except ValueError: count += 1
    else: raise AssertionError('Invalid sensor value accepted')
    frames = simulate()
    assert all(len(line)==16 for frame in frames for line in frame['lcd']); count += 1
    assert [f['t'] for f in frames if f['uart']] == [0,30,60]; count += 1
    assert all(f['red']=='OFF' or f['blue']=='OFF' for f in frames); count += 1
    assert frames[25]['red']=='SOLID' and frames[58]['blue']=='SOLID'; count += 1
    assert frames[36]['blue']=='FADE' and frames[72]['blue']=='OFF'; count += 1
    assert frames[12]['setpoint']==73 and frames[43]['setpoint']==71; count += 1
    print(f'PASS: {count} software checks (state, LEDs, buttons, bounds, sensor error, LCD, UART).')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--test', action='store_true')
    modes.add_argument('--simulate', action='store_true')
    modes.add_argument('--hardware', action='store_true')
    parser.add_argument('--log', type=Path)
    parser.add_argument('--port', default='/dev/serial0')
    parser.add_argument('--baud', type=int, default=BAUD)
    parser.add_argument('--interval', type=float, default=TELEMETRY_SECONDS)
    parser.add_argument('--red', type=int, default=18)
    parser.add_argument('--blue', type=int, default=23)
    parser.add_argument('--mode-pin', type=int, default=24)
    parser.add_argument('--up', type=int, default=25)
    parser.add_argument('--down', type=int, default=12)
    parser.add_argument('--lcd-pins', type=int, nargs=6, default=[17,27,5,6,13,26],
                        metavar='BCM', help='RS EN D4 D5 D6 D7')
    args = parser.parse_args()
    if args.interval <= 0 or args.baud <= 0: parser.error('Positive interval and baud required')
    if args.hardware:
        hardware(args)
    elif args.test:
        self_test()
    else:
        frames = simulate()
        print('SOFTWARE SIMULATION: no physical sensor or GPIO readings')
        for frame in frames:
            if frame['event'] or frame['uart'] or frame['t'] in (25,32,58,67,85):
                print(json.dumps(frame))
        if args.log: args.log.write_text(json.dumps(frames, indent=2))


if __name__ == '__main__':
    main()
