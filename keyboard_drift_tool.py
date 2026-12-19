"""Keyboard Drift Tool - drift Forza Horizon on a keyboard like you have a wheel.

Turns the keyboard into a virtual Xbox 360 pad (ViGEmBus + vgamepad) for gas, brake,
clutch, handbrake, gear shifts and steering. Steering goes to the pad's stick as an instant
full-lock / centre, and the game smooths it exactly like keyboard steering.

Why: on keyboard Forza zeroes the throttle whenever the brake is held. From a pad the
triggers are independent, so gas + brake work together (left-foot braking, burnouts).

Smart features (read the game's Data Out telemetry, 127.0.0.1:5300):
  - auto-clutch shifts, rev-matched downshifts (gear ratios learned and saved per car)
  - anti-stall: beats the game's own ~1 s "dead throttle" clutch takeover at low revs
  - clutch kick when revs bog at crawling speed
  - burnout mode: hold gas + brake from a standstill
Without telemetry it still works as plain pedals + auto-clutch shifts.
Telemetry packets are forwarded to 127.0.0.1:5301 for tools/telemetry_viewer.py.

Keys are ignored while another window is in front (no stray inputs while you alt-tab).

No micro-stutter: Forza hitches for a frame every time it flips between keyboard and pad
input. While you drive, a low-level keyboard hook hides the driving keys from the game, so it
only ever sees the pad (menus and other windows get the keyboard as usual). F11 switches back
to the game's own keyboard steering.

Keys (change them in the constants below):
  UP gas | DOWN or Left Shift brake | E / Q shift up / down | Left Alt clutch
  Space handbrake | LEFT / RIGHT steering | F11 old keyboard steering | F12 pause | Ctrl+C exit

Run: python keyboard_drift_tool.py
"""
import ctypes
import json
import os
import math
import socket
import struct
import threading
import time

import vgamepad as vg

B = vg.XUSB_BUTTON

# --- keyboard keys ---
VK_UP, VK_DOWN, VK_E, VK_Q, VK_F12 = 0x26, 0x28, 0x45, 0x51, 0x7B
GAS_KEY, BRAKE_KEY, SHIFT_UP_KEY, SHIFT_DOWN_KEY = VK_UP, VK_DOWN, VK_E, VK_Q
BRAKE_KEY_2 = 0xA0           # Left Shift = second brake key (same as DOWN)
HANDBRAKE_KEY = 0x20          # Space    -> pad A
CLUTCH_KEY = 0xA4             # Left Alt -> pad LB

# --- pad buttons as bound in the game's controller layout ---
PAD_CLUTCH = B.XUSB_GAMEPAD_LEFT_SHOULDER     # LB
PAD_SHIFT_UP = B.XUSB_GAMEPAD_B
PAD_SHIFT_DOWN = B.XUSB_GAMEPAD_X
PAD_HANDBRAKE = B.XUSB_GAMEPAD_A

# --- shifts (ms) ---
CLUTCH_BEFORE_SHIFT_MS = 8
SHIFT_HOLD_MS = 30
CUT_GAS_ON_UPSHIFT = True
HANDBRAKE_WITH_CLUTCH = True
CLUTCH_BEFORE_HANDBRAKE_MS = 10

# --- smart downshift ---
SMART_DOWNSHIFT = True
REVMATCH_TIMEOUT_MS = 350     # never hold the clutch longer than this
REVMATCH_OK = 0.93            # release clutch once rpm >= 93% of target (the clutch adds the rest)
REVMATCH_BLIP_UNTIL = 0.88    # stop the gas blip at 88% of target - revs keep rising a bit on their own
REVMATCH_MAX_FRACTION = 0.95  # never blip above 95% of max rpm (no bouncing off the limiter)

# --- anti-stall ---
ANTISTALL = True
# Gears where anti-stall works. TEST: off on 1st and 2nd (they break traction on their own);
# to turn it back on there: ANTISTALL_GEARS = set(range(1, 11))
ANTISTALL_GEARS = set(range(1, 11))
ANTISTALL_MARGIN_RPM = 1200   # hold clutch when rpm < idle + this - BEFORE the game grabs it (~1.5k)
ANTISTALL_MARGIN_ON_GAS_RPM = 600  # on the gas: catch a bog only below idle + this
# On gas: drop the clutch once rpm reaches this share of the real limiter. Kept as low as
# works (higher = longer wait before the car moves); taller gears need more:
#   ~2200 / ~3000 / ~5450 / ~8900 rpm on a 9.9k limiter
LAUNCH_FRACTION_BY_GEAR = {1: 0.22, 2: 0.30, 3: 0.55}   # gear 4 and up: LAUNCH_FRACTION_HIGH
LAUNCH_FRACTION_HIGH = 0.90
# Still rolling (drift slowed right down, not stopped): the car already moves, less is needed.
# 3rd ~4000 rpm (drops land ~4200-4400 because revs climb fast). Other gears: as above.
LAUNCH_ROLLING_BY_GEAR = {3: 0.40}
ROLLING_KMH = 5              # above this speed counts as rolling
BURNOUT_MODE = True          # gas + brake held together: anti-stall and lug kicks stay out
BURNOUT_STAND_KMH = 1        # standing still (below 1 km/h): gas first ...
BURNOUT_LAUNCH_RPM = {1: 3000, 2: 3500, 3: 8000, 4: 9000}  # tall gears: high revs so the tyres spin, not grip  # clutch kick so the car starts to roll ...
BURNOUT_BRAKE_DELAY_MS = 120 # ... the brake goes through at least this long after it ...
BURNOUT_ROLL_KMH = 1.5       # ... once the car actually rolls ...
BURNOUT_BRAKE_MIN_RPM = {1: 2500, 2: 3000, 3: 3500, 4: 4000}  # ... and revs are strong enough
BURNOUT_BRAKE_MAX_WAIT_MS = 400  # ... but never later than this ...
BURNOUT_BRAKE_MAX_KMH = 4    # ... or than the car reaching this speed (a burnout, not a launch)
LUG_KICK = True              # kick the clutch when revs stay stuck low on full gas
LUG_RPM_FRACTION = 0.40      # 'low' = below 40% of the limiter (~4000)
LUG_MS = 400                 # stuck this long ...
LUG_RISE_RPM = 150           # ... without climbing more than this
LUG_MAX_KMH = 30             # only when the car crawls (in a long arc at speed you drive it yourself)
LUG_KICK_ADD_RPM = 1500      # the kick lets revs climb at least this much above where they were stuck
BOG_WINDOW_MS = 700           # if the engine bogs again this soon after a drop,
BOG_BOOST = 1.5               # the next drop waits for 1.5x the revs (max ~97% of limiter)
LAUNCH_TIMEOUT_MS = 450       # drop the clutch after this long even if revs did not get there
PLATEAU_MS = 50               # revs stopped climbing this long = on the limiter -> drop now
LIMITER_FRACTION = 0.90       # real rev limiter ~90% of the max rpm the game reports (9.9k of 11k)
ANTISTALL_COOLDOWN_MS = 150   # after a drop, give the engine this long before catching it again

POLL_SECONDS = 0.004
ONLY_WHEN_GAME_FOCUSED = True   # ignore keys while another window is in front
TEL_PORT, FORWARD_PORT = 5300, 5301
# Steering recorder: writes what the game does with the keyboard steering (telemetry Steer,
# offset 320) next to the arrow-key states, so the pad steering can copy its smoothing.
STEER_LOG = False             # True = write steer_logs/*.csv (steering / key debugging)
VK_LEFT, VK_RIGHT = 0x25, 0x27
INPUT_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "steer_logs",
                              time.strftime("input_%Y-%m-%d_%H-%M-%S.csv"))   # every key change + steering mode
STEER_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "steer_logs",
                              time.strftime("steer_%Y-%m-%d_%H-%M-%S.csv"))
CAR_GEARS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "car_gears.json")

# --- pad steering + key hiding (fixes the micro-stutter) ---
# FH6 hitches (one doubled frame) on every switch of the "active device": any key press while
# a pad trigger/button is held flips it to keyboard and back (measured with PresentMon).
# So while driving, the driving keys are hidden from the game by a low-level
# keyboard hook and steering goes to the pad's left stick with keyboard-like smoothing.
PAD_STEERING = True           # F11 toggles it while driving (compare old/new steering)
STEER_ATTACK_S = 0.15         # steering centre -> full lock takes this long while an arrow is held
STEER_RELEASE_S = 0.15        # full lock -> centre; same speed = steady sweep like keyboard steering
# The game bends the stick before it steers: nothing below ~34% of travel (deadzone), then a
# curve (measured from telemetry Steer, offset 320, with the game's default controller settings).
# Without undoing it, a left-right sweep stalled in the middle and then snapped (spins).
# (stick, steering it gives) - the program sends the stick that gives the steering it wants.
STICK_CURVE = [(0.0, 0.0), (0.34, 0.0), (0.4, 0.055), (0.5, 0.142), (0.6, 0.276),
               (0.7, 0.484), (0.8, 0.677), (0.9, 0.874), (1.0, 1.0)]
STEER_SPEED_STEP = 1.25       # PageUp = faster steering, PageDown = slower (x1.25 per press)
VK_TOGGLE_STEER, VK_STEER_FASTER, VK_STEER_SLOWER, VK_TAB = 0x7A, 0x21, 0x22, 0x09
VK_STEER_RAW = 0x24           # Home: instant <-> smooth (program's own ramp below)
# INSTANT (default): the stick jumps to full lock / centre like a key press and the game smooths
# it itself, exactly like keyboard steering. Tested: feels the same as the keyboard. The
# program's extra ramp on top was double smoothing (car kept turning after release, overshoot).
STEER_RAW = True
HIDDEN_KEYS = {0x25, 0x27, VK_UP, VK_DOWN, 0xA0, VK_E, VK_Q, 0x20, 0xA4}   # arrows, LShift, E, Q, Space, LAlt
HOTKEYS = {VK_TOGGLE_STEER, VK_STEER_FASTER, VK_STEER_SLOWER, VK_STEER_RAW}          # always hidden while in game

user32 = ctypes.windll.user32
lock = threading.Lock()


kernel32 = ctypes.windll.kernel32
GAME_EXES = {"forzahorizon6.exe", "forzahorizon5.exe", "forzahorizon4.exe"}
_focus_cache = [0.0, False]


def game_focused():
    """True only while a Forza Horizon window is in front. Pad input reaches the game even
    when it is minimized, so without this, typing in other apps pressed buttons in Forza."""
    now = time.monotonic()
    if now - _focus_cache[0] < 0.1:
        return _focus_cache[1]
    ok = False
    hwnd = user32.GetForegroundWindow()
    if hwnd:
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = kernel32.OpenProcess(0x1000, False, pid.value)   # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            buf = ctypes.create_unicode_buffer(520)
            size = ctypes.c_ulong(520)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                ok = os.path.basename(buf.value).lower() in GAME_EXES
            kernel32.CloseHandle(h)
    _focus_cache[0], _focus_cache[1] = now, ok
    return ok


import ctypes.wintypes as wt

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.CallNextHookEx.argtypes = [wt.HANDLE, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HANDLE
INJECT_TAG = 0x4B445431        # our own injected keys carry this and pass the hook


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTU(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTU)]


def send_key(vk, up):
    """Inject a key the hook lets through (tagged)."""
    ext = 1 if vk in (0x25, 0x26, 0x27, 0x28) else 0
    scan = user32.MapVirtualKeyW(vk, 0)
    inp = INPUT(type=1, u=_INPUTU(ki=KEYBDINPUT(vk, scan, ext | (2 if up else 0), 0, INJECT_TAG)))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


class KeyHook:
    """Low-level keyboard hook. Sees every key (so it knows their state even when hidden) and
    swallows HIDDEN_KEYS while `hide` is on, HOTKEYS while `in_game` is on."""

    def __init__(self):
        self.down = {}            # vk -> held (physical, as the hook saw it)
        self.hide = False
        self.in_game = False
        self.alive = False
        self.alt_passed = False   # Alt was handed to Windows for Alt+Tab
        self._proc = HOOKPROC(self._cb)
        threading.Thread(target=self._run, daemon=True).start()

    def _cb(self, n, wparam, lparam):
        if n == 0:
            k = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if k.dwExtraInfo != INJECT_TAG:
                vk, up = k.vkCode, bool(k.flags & 0x80)
                self.down[vk] = not up
                if vk == VK_TAB and not up and self.hide and self.down.get(0xA4):
                    # Alt+Tab while Alt is hidden: give Windows its Alt so Alt+Tab still works
                    send_key(0xA4, False)
                    self.alt_passed = True
                elif vk == 0xA4 and up and self.alt_passed:
                    self.alt_passed = False
                    return user32.CallNextHookEx(None, n, wparam, lparam)
                elif (self.hide and vk in HIDDEN_KEYS) or (self.in_game and vk in HOTKEYS):
                    return 1
        return user32.CallNextHookEx(None, n, wparam, lparam)

    def _run(self):
        if not user32.SetWindowsHookExW(13, self._proc, None, 0):   # WH_KEYBOARD_LL
            log("keyboard hook FAILED - pad steering off")
            return
        self.alive = True
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass

    def set_hide(self, on):
        if on == self.hide:
            return
        if on:
            # keys the game already saw pressed would stay stuck in it: release them there first
            for vk in HIDDEN_KEYS:
                if self.down.get(vk):
                    send_key(vk, True)
        self.hide = on


HOOK = None


def held(vk):
    if HOOK is not None and HOOK.alive and (vk in HIDDEN_KEYS or vk in HOTKEYS):
        return bool(HOOK.down.get(vk))
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def log(msg):
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


class Telemetry:
    """Reads FH Data Out (dash format, 324 bytes) and learns gear ratios."""

    def __init__(self):
        self.t = 0.0
        self.rpm = self.idle = self.max_rpm = 0.0
        self.gear = 0
        self.clutch = 0
        self.speed_kmh = 0.0
        self.wheel = 0.0          # driven-wheel rotation speed, rad/s
        self.ratios = {}          # gear -> engine rad/s per wheel rad/s
        self.outliers = {}
        # Learned gear ratios are remembered per car (CarOrdinal) in car_gears.json next to
        # this script, so a known car has smart downshifts right away. A changed tune is
        # caught by the outlier rule (~1 s on each gear) and saved again.
        self.car = None
        self.store = self._load_store()
        self.dirty = False
        self.ok_shown = False
        threading.Thread(target=self._run, daemon=True).start()

    # --- per-car memory ---
    def _load_store(self):
        try:
            with open(CAR_GEARS_FILE, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def save(self):
        if self.car is None or not self.ratios:
            return
        self.store[str(self.car)] = {str(g): round(r, 4) for g, r in self.ratios.items()}
        try:
            tmp = CAR_GEARS_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.store, f, indent=1)
            os.replace(tmp, CAR_GEARS_FILE)
            self.dirty = False
        except OSError as e:
            log(f"could not save car_gears.json: {e}")

    def _switch_car(self, car):
        if self.car is not None and self.dirty:
            self.save()
        self.car = car
        saved = self.store.get(str(car), {})
        self.ratios = {int(g): r for g, r in saved.items()}
        self.outliers = {}
        self.dirty = False
        if saved:
            log(f"car {car}: loaded saved gears " + ", ".join(f"{g}:{r:.1f}" for g, r in sorted(self.ratios.items())))
        else:
            log(f"car {car}: new car, learning gears (drive a minute through all gears)")

    def fresh(self):
        return time.monotonic() - self.t < 0.25

    def target_rpm(self, gear):
        r = self.ratios.get(gear)
        if not r:
            return None
        target = self.wheel * r * 60 / (2 * math.pi)
        return min(max(target, self.idle), self.max_rpm * REVMATCH_MAX_FRACTION)

    def _run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", TEL_PORT))
        fwd = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        slog, sbuf, sflush = None, [], 0.0
        if STEER_LOG:
            os.makedirs(os.path.dirname(STEER_LOG_FILE), exist_ok=True)
            slog = open(STEER_LOG_FILE, "w", encoding="utf-8")
            slog.write("t,steer,left,right,speed_kmh,gear,gas,brake,hb,yaw,stick\n")
        while True:
            data, _ = sock.recvfrom(2048)
            try:
                fwd.sendto(data, ("127.0.0.1", FORWARD_PORT))
            except OSError:
                pass
            if len(data) < 321 or struct.unpack_from("<i", data, 0)[0] == 0:
                continue
            max_rpm, idle, rpm = struct.unpack_from("<fff", data, 8)
            fl, fr, rl, rr = struct.unpack_from("<ffff", data, 100)
            drive = struct.unpack_from("<i", data, 224)[0]   # 0 FWD, 1 RWD, 2 AWD
            car = struct.unpack_from("<i", data, 212)[0]
            if car != self.car:
                self._switch_car(car)
            wheel = (abs(fl) + abs(fr)) / 2 if drive == 0 else (abs(rl) + abs(rr)) / 2
            gear, clutch, hb = data[319], data[317], data[318]
            self.speed_kmh = struct.unpack_from("<f", data, 256)[0] * 3.6
            self.max_rpm, self.idle, self.rpm = max_rpm, idle, rpm
            self.wheel, self.gear, self.clutch = wheel, gear, clutch
            self.t = time.monotonic()
            if slog is not None and len(data) >= 323:
                sbuf.append(f"{self.t:.4f},{struct.unpack_from('<b', data, 320)[0]},{int(held(VK_LEFT))},"
                            f"{int(held(VK_RIGHT))},{self.speed_kmh:.1f},{gear},{data[315]},{data[316]},{hb},"
                            f"{struct.unpack_from('<f', data, 48)[0]:.4f},{STICK[0]:.3f}\n")
                if self.t - sflush > 2:
                    slog.write("".join(sbuf)); slog.flush()
                    sbuf.clear(); sflush = self.t
            if not self.ok_shown:
                self.ok_shown = True
                log(f"telemetry OK (idle {idle:.0f}, max {max_rpm:.0f}, drive {drive})")
            # learn ratio: clutch fully engaged, in gear, wheels turning
            if 1 <= gear <= 10 and clutch == 0 and hb == 0 and wheel > 15 and rpm > idle + 500:
                r = (rpm * 2 * math.pi / 60) / wheel
                old = self.ratios.get(gear)
                if old is None or abs(r - old) / old < 0.2:
                    self.ratios[gear] = r if old is None else old * 0.9 + r * 0.1
                    self.outliers[gear] = 0
                    self.dirty = True
                else:   # far off: accept only if it stays that way ~1 s (a different car)
                    self.outliers[gear] = self.outliers.get(gear, 0) + 1
                    if self.outliers[gear] > 60:
                        self.ratios[gear], self.outliers[gear] = r, 0
                        self.dirty = True
                        log(f"gear {gear} ratio changed (new tune?): now {r:.2f}")


class Pad:
    def __init__(self, tel):
        self.tel = tel
        self.pad = vg.VX360Gamepad()
        self.gas = self.brake = 0
        self.want_gas = 0
        self.gas_mode = None      # None | "cut" | "blip"
        self.shifting = False
        self.hb_held = self.cl_held = self.auto_clutch = self.antistall = False
        self.launch_start = None
        self.last_drop = 0.0
        self.boosted = False
        self.lug_start = None
        self.lug_rpm = 0.0
        self.burnout_phase = None
        self.burnout_t = 0.0
        self.burnout_drop = None
        self.stand_since = None
        self.want_brake = 0
        self.brake_mask = False
        self.kick_floor = 0.0
        self.peak_rpm = self.peak_t = 0.0
        self.limiter = 0.0
        self.stick_sent = 0

    # --- low level ---
    def _apply_gas(self):
        gas = {"cut": 0, "blip": 255}.get(self.gas_mode, self.want_gas)
        if gas != self.gas:
            self.gas = gas
            self.pad.right_trigger(value=gas)
            self.pad.update()

    def _apply_clutch(self):
        on = (self.cl_held or self.auto_clutch or self.antistall
              or (HANDBRAKE_WITH_CLUTCH and self.hb_held))
        (self.pad.press_button if on else self.pad.release_button)(button=PAD_CLUTCH)
        self.pad.update()

    def set_pedals(self, gas, brake):
        with lock:
            self.want_gas = gas
            self.want_brake = brake
            self._apply_gas()
            self._apply_brake()

    def _apply_brake(self):
        brake = 0 if self.brake_mask else self.want_brake
        if brake != self.brake:
            self.brake = brake
            self.pad.left_trigger(value=brake)
            self.pad.update()

    def set_brake_mask(self, on):
        with lock:
            self.brake_mask = on
            self._apply_brake()

    def set_gas_mode(self, mode):
        with lock:
            self.gas_mode = mode
            self._apply_gas()

    def set_auto_clutch(self, on):
        with lock:
            self.auto_clutch = on
            self._apply_clutch()

    def set_antistall(self, on):
        with lock:
            if on != self.antistall:
                self.antistall = on
                self._apply_clutch()

    def button(self, btn, down):
        with lock:
            (self.pad.press_button if down else self.pad.release_button)(button=btn)
            self.pad.update()

    def set_held_buttons(self, handbrake, clutch):
        with lock:
            hb_newly = handbrake and not self.hb_held
            self.hb_held, self.cl_held = handbrake, clutch
            self._apply_clutch()
            if hb_newly and HANDBRAKE_WITH_CLUTCH:
                time.sleep(CLUTCH_BEFORE_HANDBRAKE_MS / 1000)
            (self.pad.press_button if handbrake else self.pad.release_button)(button=PAD_HANDBRAKE)
            self.pad.update()

    # --- shifts ---
    def _press_gear(self, btn):
        self.button(btn, True)
        time.sleep(SHIFT_HOLD_MS / 1000)
        self.button(btn, False)

    def _upshift(self):
        t = self.tel
        new_gear = t.gear + 1
        burnout = self.want_gas > 0 and self.want_brake > 0   # shifting mid-burnout: keep it spinning
        if CUT_GAS_ON_UPSHIFT:
            self.set_gas_mode("cut")     # mid-burnout too: same as the simple version, no jumps
        self.set_auto_clutch(True)
        time.sleep(CLUTCH_BEFORE_SHIFT_MS / 1000)
        self._press_gear(PAD_SHIFT_UP)
        self.set_gas_mode(None)
        # Upshift at low speed: the new gear would drop revs near idle and the game would grab
        # the clutch (1 s dead gas). Hand the clutch straight to anti-stall instead of releasing.
        predicted = t.target_rpm(new_gear) if t.fresh() else None
        if (ANTISTALL and not burnout and new_gear in ANTISTALL_GEARS and predicted is not None
                and predicted < t.idle + ANTISTALL_MARGIN_RPM):
            self.launch_start = None
            self.boosted = False
            self.kick_floor = 0.0
            self.set_antistall(True)
            log(f"shift UP -> gear {new_gear} at low revs (would be {predicted:.0f}): clutch kept for anti-stall")
        else:
            self.set_antistall(False)
            log("shift UP" + (" (in burnout)" if burnout else ""))
        self.set_auto_clutch(False)

    def _downshift(self):
        t = self.tel
        self.set_antistall(False)   # the tick re-engages it afterwards if revs are low
        new_gear = t.gear - 1
        target0 = t.target_rpm(new_gear) if (SMART_DOWNSHIFT and t.fresh() and 2 <= t.gear <= 10) else None
        if target0 is None:
            self._press_gear(PAD_SHIFT_DOWN)       # plain: the game handles it
            why = "no telemetry" if not t.fresh() else f"ratio for gear {new_gear} not learned yet"
            log(f"shift DOWN (plain, {why})")
            return
        rpm0 = t.rpm
        self.set_auto_clutch(True)
        self.set_gas_mode("blip")
        time.sleep(CLUTCH_BEFORE_SHIFT_MS / 1000)
        self._press_gear(PAD_SHIFT_DOWN)
        start = time.monotonic()
        target = target0
        while (time.monotonic() - start) * 1000 < REVMATCH_TIMEOUT_MS:
            target = t.target_rpm(new_gear) or target
            if t.rpm >= target * REVMATCH_OK:
                break
            self.set_gas_mode("blip" if t.rpm < target * REVMATCH_BLIP_UNTIL else "cut")
            time.sleep(0.003)
        ms = (time.monotonic() - start) * 1000
        self.set_gas_mode(None)
        self.set_auto_clutch(False)
        log(f"shift DOWN smart -> gear {new_gear}: rpm {rpm0:.0f} -> {t.rpm:.0f}, target {target:.0f}, {ms:.0f} ms")

    def shift(self, up):
        if self.shifting:
            return
        self.shifting = True

        def run():
            try:
                self._upshift() if up else self._downshift()
            finally:
                self.set_gas_mode(None)
                self.shifting = False

        threading.Thread(target=run, daemon=True).start()

    # --- anti-stall (called every tick) ---
    def antistall_tick(self):
        t = self.tel
        if t.fresh() and t.speed_kmh < 1.0 and self.want_gas == 0:
            if self.stand_since is None:
                self.stand_since = time.monotonic()
        elif not (self.want_gas > 0 and self.want_brake > 0):
            self.stand_since = None
        if self.shifting:
            return                       # the shift itself decides what to do with the clutch
        if BURNOUT_MODE and self.want_gas > 0 and self.want_brake > 0:
            # Gas + brake together = burnout / left-foot braking: no repeated kicks (they made
            # revs bounce 0-100%). Standing still, the game grabs the clutch if brake arrives with
            # gas, so do what works by hand: gas first (short clutch kick, car starts to roll),
            # THEN let the brake through.
            self.lug_start = None
            now = time.monotonic()
            if self.burnout_phase is None:
                # only from a real stop (car not moving at all): a crawling drift never gets below
                # 1 km/h, so it never starts the burnout launch
                standing = t.fresh() and t.speed_kmh < BURNOUT_STAND_KMH
                self.burnout_phase = "launch" if standing else "done"
                self.burnout_t, self.burnout_drop = now, None
                if standing:
                    self.set_brake_mask(True)
                    if t.rpm < BURNOUT_LAUNCH_RPM.get(t.gear, 7000):
                        self.set_antistall(True)
                    log(f"burnout: start from {t.rpm:.0f} rpm - gas first, brake held back")
            if self.burnout_phase == "launch":
                if self.burnout_drop is None:
                    if (not self.antistall or t.rpm >= BURNOUT_LAUNCH_RPM.get(t.gear, 7000)
                            or (now - self.burnout_t) * 1000 > LAUNCH_TIMEOUT_MS):
                        self.set_antistall(False)
                        self.burnout_drop = now
                elif ((now - self.burnout_drop) * 1000 >= BURNOUT_BRAKE_DELAY_MS
                      and ((t.speed_kmh >= BURNOUT_ROLL_KMH
                            and t.rpm >= BURNOUT_BRAKE_MIN_RPM.get(t.gear, 4000))
                           or t.speed_kmh >= BURNOUT_BRAKE_MAX_KMH
                           or (now - self.burnout_drop) * 1000 >= BURNOUT_BRAKE_MAX_WAIT_MS)):
                    self.set_brake_mask(False)
                    self.burnout_phase = "done"
                    log(f"burnout: brake on at {t.rpm:.0f} rpm, {t.speed_kmh:.0f} km/h")
                return
            if self.antistall:
                log(f"anti-stall: off for gas+brake, rpm {t.rpm:.0f}")
            self.set_antistall(False)
            return
        if self.burnout_phase is not None and self.brake_mask:
            self.set_brake_mask(False)
        self.burnout_phase = None
        if not ANTISTALL or not t.fresh() or t.gear not in ANTISTALL_GEARS:
            if self.antistall:
                log(f"anti-stall: released (gear {t.gear}, shifting {self.shifting}, fresh {t.fresh()})")
            self.set_antistall(False)
            return
        # off the gas: catch early (before the game does); on the gas: only a real bog,
        # otherwise a low launch target on 1st would re-catch itself right after the drop
        margin = ANTISTALL_MARGIN_RPM if self.want_gas == 0 else ANTISTALL_MARGIN_ON_GAS_RPM
        low = t.rpm < t.idle + margin
        now = time.monotonic()
        if not self.antistall:
            # Engage when revs fall near idle - also ON the gas: after a clutch drop in a high
            # gear at almost zero speed the engine bogs again; catch it before the game does.
            if low and (now - self.last_drop) * 1000 > ANTISTALL_COOLDOWN_MS:
                self.set_antistall(True)
                self.launch_start = None
                # bogged right after the last drop -> not enough revs: go to max next time
                self.boosted = (now - self.last_drop) * 1000 < BOG_WINDOW_MS
                self.kick_floor = 0.0
                log(f"anti-stall: clutch held (rpm {t.rpm:.0f}, gas {'on' if self.want_gas else 'off'}"
                    f"{', BOG -> more revs' if self.boosted else ''})")
                return
            # Lugging: full gas in a tall gear, revs stuck low and not climbing (car crawls).
            # Give it a short clutch kick so the wheels break loose.
            limiter = t.max_rpm * LIMITER_FRACTION
            if (LUG_KICK and self.want_gas > 0 and t.gear >= 2
                    and t.rpm < limiter * LUG_RPM_FRACTION
                    and t.speed_kmh < LUG_MAX_KMH
                    and (now - self.last_drop) * 1000 > ANTISTALL_COOLDOWN_MS):
                if self.lug_start is None or t.rpm > self.lug_rpm + LUG_RISE_RPM:
                    self.lug_start, self.lug_rpm = now, t.rpm     # (re)start: revs still climbing
                elif (now - self.lug_start) * 1000 > LUG_MS:
                    self.set_antistall(True)
                    self.launch_start = None
                    self.boosted = False
                    self.lug_start = None
                    self.kick_floor = t.rpm + LUG_KICK_ADD_RPM
                    log(f"anti-stall: LUG kick (rpm stuck at {t.rpm:.0f}, gear {t.gear}, {t.speed_kmh:.0f} km/h)")
            else:
                self.lug_start = None
            return
        if self.want_gas > 0:
            if self.launch_start is None:
                self.launch_start = now
                self.peak_rpm, self.peak_t = t.rpm, now
            if t.rpm > self.peak_rpm + 50:
                self.peak_rpm, self.peak_t = t.rpm, now
            limiter = t.max_rpm * LIMITER_FRACTION
            rolling = t.speed_kmh > ROLLING_KMH
            frac = LAUNCH_FRACTION_BY_GEAR.get(t.gear, LAUNCH_FRACTION_HIGH)
            if rolling:
                frac = LAUNCH_ROLLING_BY_GEAR.get(t.gear, frac)
            launch_rpm = limiter * frac
            if self.boosted:
                launch_rpm = min(launch_rpm * BOG_BOOST, limiter * 0.97)
            launch_rpm = max(launch_rpm, t.idle + 1000, self.kick_floor)
            # plateau only counts high up (a brief pause in revs at 4-5k is not the limiter)
            plateau = (now - self.peak_t) * 1000 > PLATEAU_MS and t.rpm > limiter * 0.85
            timeout = (now - self.launch_start) * 1000 > LAUNCH_TIMEOUT_MS
            if t.rpm >= launch_rpm or plateau or timeout:
                self.set_antistall(False)
                self.last_drop = now
                why = "target" if t.rpm >= launch_rpm else ("limiter" if plateau else "timeout")
                log(f"anti-stall: clutch dropped at rpm {t.rpm:.0f} (gear {t.gear}, {t.speed_kmh:.0f} km/h, target {launch_rpm:.0f}, "
                    f"{why}, {(now - self.launch_start) * 1000:.0f} ms)")
        else:
            self.launch_start = None

    def set_stick(self, v):
        """Left stick X, v in -1..1 (pad steering)."""
        val = max(-32767, min(32767, int(round(v * 32767))))
        STICK[0] = v      # logged as sent (after the curve correction)
        with lock:
            if val != self.stick_sent:
                self.stick_sent = val
                self.pad.left_joystick(x_value=val, y_value=0)
                self.pad.update()

    def release_all(self):
        with lock:
            self.pad.reset()
            self.pad.update()
            self.stick_sent = 0
            STICK[0] = 0.0
            self.gas = self.brake = self.want_gas = 0
            self.gas_mode = None
            self.hb_held = self.cl_held = self.auto_clutch = self.antistall = False
            self.brake_mask = False
            self.want_brake = 0


TEL = None
STICK = [0.0]


def stick_for(steer):
    """Stick position that makes the game steer by `steer` (-1..1): undoes deadzone + curve."""
    a = abs(steer)
    if a < 1e-4:
        return 0.0
    for (s0, g0), (s1, g1) in zip(STICK_CURVE, STICK_CURVE[1:]):
        if g1 > g0 and a <= g1:
            return math.copysign(s0 + (s1 - s0) * (a - g0) / (g1 - g0), steer)
    return math.copysign(1.0, steer)


def steer_step(s, target, dt, attack_s, release_s):
    """Move the stick toward target like keyboard steering: centre at the release rate,
    away from centre at the attack rate (a reversal first returns to centre)."""
    if target == 0 or s * target < 0:
        d = dt / release_s
        if abs(s) <= d:
            return 0.0 if target == 0 else math.copysign(min(1.0, (d - abs(s)) * release_s / attack_s), target)
        return s - math.copysign(d, s)
    return max(-1.0, min(1.0, s + target * dt / attack_s))


def main():
    global TEL, HOOK
    tel = TEL = Telemetry()
    pad = Pad(tel)
    HOOK = KeyHook()
    steer_on = PAD_STEERING
    speed = 1.0
    raw = STEER_RAW
    stick = 0.0
    last_tick = time.monotonic()
    last_watch = 0.0
    ilog = None
    if STEER_LOG:
        os.makedirs(os.path.dirname(INPUT_LOG_FILE), exist_ok=True)
        ilog = open(INPUT_LOG_FILE, "w", encoding="utf-8")
        ilog.write("t,vk,down,mode\n")
    ikeys = sorted(HIDDEN_KEYS)
    iprev = {vk: False for vk in ikeys}
    imode = None
    iflush = 0.0
    log("Keyboard Drift Tool ON (smart clutch + pad steering). F11 old steering, F12 pause, Ctrl+C exit.")
    log(f"pad steering {'ON' if steer_on else 'OFF'}: F11 = old/new steering, PageUp/PageDown = faster/slower, Home = instant/smooth")
    log("waiting for telemetry on 127.0.0.1:5300 ...")
    paused = False
    prev = {VK_F12: False, SHIFT_UP_KEY: False, SHIFT_DOWN_KEY: False,
            HANDBRAKE_KEY: False, CLUTCH_KEY: False,
            VK_TOGGLE_STEER: False, VK_STEER_FASTER: False, VK_STEER_SLOWER: False, VK_STEER_RAW: False}
    last_ratio_log = 0
    focused = True
    while True:
        now = {k: held(k) for k in prev}
        f = (not ONLY_WHEN_GAME_FOCUSED) or game_focused()
        if f != focused:
            focused = f
            if not focused:
                pad.release_all()
                log("game not in focus: pedals released, keys ignored")
            else:
                log("game in focus: pedals active")
                pad.set_held_buttons(now[HANDBRAKE_KEY], now[CLUTCH_KEY])
        HOOK.in_game = focused
        if not focused:
            HOOK.set_hide(False)
            stick = 0.0
            prev = now
            last_tick = time.monotonic()
            time.sleep(POLL_SECONDS)
            continue
        # --- pad steering ---
        if now[VK_TOGGLE_STEER] and not prev[VK_TOGGLE_STEER]:
            steer_on = not steer_on
            log("steering: PAD (keys hidden from the game)" if steer_on else "steering: KEYBOARD (old way)")
        if now[VK_STEER_FASTER] and not prev[VK_STEER_FASTER]:
            speed *= STEER_SPEED_STEP
            log(f"pad steering faster: full lock in {STEER_ATTACK_S / speed * 1000:.0f} ms, back in {STEER_RELEASE_S / speed * 1000:.0f} ms")
        if now[VK_STEER_SLOWER] and not prev[VK_STEER_SLOWER]:
            speed /= STEER_SPEED_STEP
            log(f"pad steering slower: full lock in {STEER_ATTACK_S / speed * 1000:.0f} ms, back in {STEER_RELEASE_S / speed * 1000:.0f} ms")
        if now[VK_STEER_RAW] and not prev[VK_STEER_RAW]:
            raw = not raw
            log("pad steering: INSTANT (no smoothing from the program, only the game's)" if raw
                else f"pad steering: SMOOTH ({STEER_ATTACK_S / speed * 1000:.0f} ms to full lock)")
        hide = steer_on and HOOK.alive and not paused and tel.fresh()
        if hide and not HOOK.hide:
            # switching to pad steering mid-corner: start where the held arrow already has the
            # wheel, not from the centre (that recentring nearly spun the car)
            stick = float(int(held(VK_RIGHT)) - int(held(VK_LEFT)))
        HOOK.set_hide(hide)
        t_now = time.monotonic()
        dt, last_tick = min(t_now - last_tick, 0.05), t_now
        if hide:
            target = int(held(VK_RIGHT)) - int(held(VK_LEFT))
            stick = float(target) if raw else steer_step(stick, target, dt, STEER_ATTACK_S / speed, STEER_RELEASE_S / speed)
            if t_now - last_watch > 0.5:
                last_watch = t_now
                # hidden keys never reach Windows' key state; if one shows up, the hook is gone
                if any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in HIDDEN_KEYS if vk != 0xA4):
                    HOOK.alive = False
                    log("keyboard hook stopped working - back to keyboard steering")
        else:
            stick = 0.0
        pad.set_stick(stick_for(stick))
        if ilog is not None:
            mode = "pad" if hide else ("kb" if steer_on is False and not paused else "menu")
            if mode != imode:
                imode = mode
                ilog.write(f"{t_now:.4f},mode,0,{mode}\n")
            for vk in ikeys:
                d = held(vk)
                if d != iprev[vk]:
                    iprev[vk] = d
                    ilog.write(f"{t_now:.4f},{vk},{int(d)},{mode}\n")
            if t_now - iflush > 2:
                iflush = t_now
                ilog.flush()
        if now[VK_F12] and not prev[VK_F12]:
            paused = not paused
            if paused:
                pad.release_all()
                HOOK.set_hide(False)
            log("PAUSED" if paused else "RESUMED")
        if not paused:
            pad.set_pedals(255 if held(GAS_KEY) else 0,
                           255 if (held(BRAKE_KEY) or held(BRAKE_KEY_2)) else 0)
            if now[SHIFT_UP_KEY] and not prev[SHIFT_UP_KEY]:
                pad.shift(True)
            if now[SHIFT_DOWN_KEY] and not prev[SHIFT_DOWN_KEY]:
                pad.shift(False)
            if (now[HANDBRAKE_KEY], now[CLUTCH_KEY]) != (prev[HANDBRAKE_KEY], prev[CLUTCH_KEY]):
                pad.set_held_buttons(now[HANDBRAKE_KEY], now[CLUTCH_KEY])
            pad.antistall_tick()
        if time.monotonic() - last_ratio_log > 30 and tel.ratios:
            last_ratio_log = time.monotonic()
            if tel.dirty:
                tel.save()
            log("learned gears: " + ", ".join(f"{g}:{r:.1f}" for g, r in sorted(tel.ratios.items())))
        prev = now
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        if TEL is not None and TEL.dirty:
            TEL.save()
            print("gears saved")
        print("bye")
