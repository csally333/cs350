"""CS 350 Milestone Three: Morse code LEDs, button and 16x2 LCD.

Software demo: python Milestone3.py --simulate
Tests:         python Milestone3.py --test
Hardware:      python3 Milestone3.py --hardware --red 18 --blue 23 --button 24

Hardware mode needs gpiozero, adafruit-blinka and adafruit-circuitpython-charlcd.
BCM pins are configurable examples, not confirmed course wiring. Verify the
LCD pinout, voltage, pull-up button, and LED resistors before connecting.
"""
import argparse
import json
import threading
import time
from dataclasses import dataclass
from enum import Enum

UNIT = 0.5  # seconds per Morse unit
MESSAGES = ('SOS', 'OK')
MORSE = {'S': '...', 'O': '---', 'K': '-.-'}


class State(Enum):
    OFF = 'OFF'
    DOT = 'DOT'
    DASH = 'DASH'


@dataclass(frozen=True)
class Action:
    state: State
    units: int
    reason: str


def message_actions(message):
    """Build actions with non-overlapping symbol, letter and word gaps."""
    actions = []
    for i, letter in enumerate(message):
        symbols = MORSE[letter]
        for j, symbol in enumerate(symbols):
            actions.append(Action(State.DOT if symbol == '.' else State.DASH,
                                  1 if symbol == '.' else 3, f'{letter} {j+1}/{len(symbols)}'))
            if j < len(symbols) - 1:
                actions.append(Action(State.OFF, 1, 'Symbol gap'))
        # Exactly 3 units between letters; 7 units after the whole message.
        actions.append(Action(State.OFF, 3 if i < len(message)-1 else 7,
                              'Letter gap' if i < len(message)-1 else 'Message gap'))
    return actions


class MorseMachine:
    """One worker owns outputs. Button callback only toggles the pending choice."""
    def __init__(self):
        self.index = 0
        self.requested = 0
        self.lock = threading.Lock()
        self.actions = message_actions(MESSAGES[0])
        self.position = 0
        self.remaining = self.actions[0].units
        self.cycle = 1

    def button_pressed(self):
        with self.lock:
            self.requested = 1 - self.requested

    def step(self):
        """Return one 500 ms output interval; commit changes at the next boundary."""
        with self.lock:
            if self.remaining == 0:
                self.position += 1
                if self.position == len(self.actions):
                    self.index = self.requested
                    self.actions = message_actions(MESSAGES[self.index])
                    self.position = 0
                    self.cycle += 1
                self.remaining = self.actions[self.position].units
            action = self.actions[self.position]
            current, requested = MESSAGES[self.index], MESSAGES[self.requested]
            line1 = f'Msg: {current}'
            line2 = f'Next: {requested}' if requested != current else action.state.value + ' ' + action.reason
            frame = dict(message=current, pending=requested, cycle=self.cycle,
                         state=action.state.value, reason=action.reason,
                         red=action.state is State.DOT, blue=action.state is State.DASH,
                         lcd=[line1[:16].ljust(16), line2[:16].ljust(16)])
            self.remaining -= 1
            return frame


def simulate(seconds=120, presses=(4, 43, 80)):
    """Run the same state machine on a deterministic virtual clock."""
    machine = MorseMachine()
    frames = []
    for tick in range(round(seconds / UNIT)):
        elapsed = tick * UNIT
        pressed = elapsed in presses
        if pressed:
            machine.button_pressed()
        frame = machine.step()
        frame.update(time=elapsed, button=pressed)
        frames.append(frame)
    return frames


def self_test():
    for message, expected in [('SOS', '...---...'), ('OK', '----.-')]:
        actions = message_actions(message)
        symbols = ''.join('.' if a.state is State.DOT else '-' for a in actions if a.state is not State.OFF)
        assert symbols == expected, (message, symbols)
        assert all(a.units == (1 if a.state is State.DOT else 3) for a in actions if a.state is not State.OFF)
        assert all(a.units == {'Symbol gap': 1, 'Letter gap': 3, 'Message gap': 7}[a.reason] for a in actions if a.state is State.OFF)
        assert all(a.state is not b.state or a.state is State.OFF for a,b in zip(actions, actions[1:]))
        assert all(b.state is State.OFF for a,b in zip(actions,actions[1:]) if a.state is not State.OFF)
    frames = simulate()
    assert all(not(f['red'] and f['blue']) and all(len(line)==16 for line in f['lcd']) for f in frames)
    assert all(f['message']=='SOS' for f in frames if f['time'] < 17)
    boundaries = [(f['time'],f['message']) for i,f in enumerate(frames) if i==0 or f['message'] != frames[i-1]['message']]
    assert [m for _,m in boundaries] == ['SOS','OK','SOS','OK'], boundaries
    # Check exact boundary times against complete message lengths.
    for i in range(1,len(frames)):
        if frames[i]['cycle'] != frames[i-1]['cycle']:
            assert frames[i-1]['reason']=='Message gap'
            assert frames[i]['state'] in ('DOT','DASH')
    cancelled = simulate(40, (2,3))
    assert all(f['message']=='SOS' for f in cancelled)
    print('PASS: Morse sequences, pulse/gap timing, exclusive LEDs, LCD width, deferred switching, double-press cancellation.')
    print('Message switches:', boundaries)
    return frames


def hardware(args):
    """Run the timed worker alongside the GPIO button callback on a Pi."""
    from gpiozero import LED, Button
    import board
    import digitalio
    import adafruit_character_lcd.character_lcd as character_lcd
    machine = MorseMachine()
    stop = threading.Event()
    red = blue = button = lcd = worker = None
    lcd_pins = []
    errors = []
    if len(set([args.red,args.blue,args.button,*args.lcd_pins])) != 9:
        raise ValueError('All GPIO assignments must be distinct.')
    try:
        red, blue = LED(args.red), LED(args.blue)
        button = Button(args.button, pull_up=True, bounce_time=0.05)
        for pin in args.lcd_pins:
            lcd_pins.append(digitalio.DigitalInOut(getattr(board, f'D{pin}')))
        lcd = character_lcd.Character_LCD_Mono(*lcd_pins, 16, 2)
        button.when_pressed = machine.button_pressed

        def blink_worker():
            last_display = None
            deadline = time.monotonic()
            try:
                while not stop.is_set():
                    frame = machine.step()
                    # Only change the necessary output; never pulse off within a dash.
                    if not frame['red']:
                        red.off()
                    if not frame['blue']:
                        blue.off()
                    if frame['red']:
                        red.on()
                    if frame['blue']:
                        blue.on()
                    display = '\n'.join(frame['lcd'])
                    if display != last_display:
                        lcd.message = display
                        last_display = display
                    deadline += UNIT
                    stop.wait(max(0, deadline - time.monotonic()))
            except Exception as exc:
                errors.append(exc)
                stop.set()
            finally:
                red.off()
                blue.off()

        worker = threading.Thread(target=blink_worker, name='morse-worker')
        worker.start()
        print('Morse controller running. Press the button to switch; Ctrl+C to stop.')
        while worker.is_alive():
            worker.join(0.2)
        if errors:
            raise RuntimeError('Morse worker failed') from errors[0]
    except KeyboardInterrupt:
        print('\nStopping controller.')
    finally:
        stop.set()
        if button is not None:
            button.when_pressed = None
        if worker is not None and worker.is_alive():
            worker.join()
        for led in (red, blue):
            if led is not None:
                led.off()
                led.close()
        if button is not None:
            button.close()
        try:
            if lcd is not None:
                lcd.clear()
        finally:
            for pin in lcd_pins:
                pin.deinit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--simulate', action='store_true')
    mode.add_argument('--test', action='store_true')
    mode.add_argument('--hardware', action='store_true')
    parser.add_argument('--red', type=int, default=18)
    parser.add_argument('--blue', type=int, default=23)
    parser.add_argument('--button', type=int, default=24)
    parser.add_argument('--lcd-pins', type=int, nargs=6, default=[25,8,7,12,16,20],
                        metavar='BCM', help='RS EN D4 D5 D6 D7; verify course wiring')
    parser.add_argument('--log', help='Save simulation frames as JSON')
    args = parser.parse_args()
    if args.hardware:
        hardware(args)
    else:
        frames = self_test() if args.test else simulate()
        if args.simulate:
            for f in frames:
                print(f"{f['time']:5.1f}s {f['message']:3} {f['state']:4} {f['reason']:12} | {' / '.join(f['lcd'])}" + (' | BUTTON' if f['button'] else ''))
        if args.log:
            with open(args.log, 'w', encoding='utf-8') as stream:
                json.dump(frames, stream, indent=2)


if __name__ == '__main__':
    main()
