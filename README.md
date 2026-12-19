<p align="center">
  <img src="assets/banner.svg" alt="Forza Keyboard Pedals" width="100%">
</p>

<p align="center">
  <b>Drive Forza Horizon on a keyboard like you have a wheel.</b><br>
  Gas and brake at the same time, burnouts, clutch kicks and rev-matched downshifts — no wheel, no gamepad.
</p>

<p align="center">
  <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D6?logo=windows&logoColor=white">
  <img alt="Python" src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="Game" src="https://img.shields.io/badge/Forza%20Horizon-6-ff3d6e">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-2ea043">
  <img alt="Status" src="https://img.shields.io/badge/status-tested%20in%20tandem%20drifts-ffb347">
</p>

<p align="center">
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-features">Features</a> ·
  <a href="#-how-it-works">How it works</a> ·
  <a href="#-faq">FAQ</a> ·
  <a href="#-по-русски">По-русски</a>
</p>

---

## 😤 The problem

You drift on a keyboard. You are good. But you are always half a step behind the wheel and gamepad players — because **Forza cuts your throttle to 0% the moment you touch the brake.**

- ❌ No left-foot braking to adjust speed mid-drift and stay glued to the lead car
- ❌ No burnouts — the car just stops
- ❌ Every brake tap jerks the car, and the chase car behind you crashes into you
- ❌ After a spin or a handbrake, the throttle is *dead for a whole second* before the engine responds

It is **not your keyboard** — every key registers fine. It is how the game treats keyboard input: brake always wins.

## ✅ The fix

Forza Keyboard Pedals turns your keyboard into a **virtual Xbox controller — but only for the pedals, clutch, handbrake and shifts.**
Steering stays on your keyboard, exactly as the game handles it today.

| | Keyboard (stock) | **Keyboard + Forza Keyboard Pedals** | Gamepad / wheel |
|---|:---:|:---:|:---:|
| Gas + brake together | ❌ | ✅ | ✅ |
| Burnout from a standstill | ❌ | ✅ | ✅ |
| Clutch kick without a handbrake jerk | ❌ | ✅ | ✅ |
| No 1-second dead throttle after a spin | ❌ | ✅ | ⚠️ |
| Consistent, fast shifts on *Manual with Clutch* | ⚠️ | ✅ auto-clutch | depends on you |
| Rev-matched downshifts | ❌ | ✅ automatic | depends on you |
| Keeps the game's keyboard steering feel | ✅ | ✅ | — |

> Built and tuned by a keyboard tandem drifter, lap after lap, from real telemetry logs.

## ✨ Features

- 🦶 **Gas + brake together** — left-foot braking for tandem drifts. Second brake key on **Left Shift** for the drift direction where ↓ is awkward.
- ⚙️ **Auto-clutch shifts** — press E / Q, the tool clutches, shifts and lets go in ~40 ms. Throttle is cut for a moment on upshifts, so no rev flare.
- 🎯 **Rev-matched downshifts** — the target rpm is computed live from wheel speed and learned gear ratios. **Gear ratios are remembered per car**, and a re-tuned gearbox is re-learned in about a second.
- 🛡️ **No more dead throttle** — Forza grabs the clutch at low revs and hands it back ~1 s later. The tool holds the clutch *before* the game can and drops it the instant you hit the gas.
- 🚀 **Clutch kick when you bog** — revs stuck low in a tall gear at crawling speed? A short clutch kick breaks the tyres loose.
- 🔥 **Burnout mode** — stand still, hold gas + brake. The tool does the "gas first, brake a split second later" trick for you. Shifting mid-burnout keeps it spinning.
- 🔧 **Clean handbrake** — clutch goes in 10 ms before the handbrake, so the throttle comes back instantly.
- 🧪 **Tools included** — live telemetry viewer and a keyboard ghosting tester.
- 🪶 One Python file, all keys and timings are plain constants at the top.

## 🚀 Quick start

**1. Install** (Windows 10/11, Python 3.10+):

```bash
git clone https://github.com/keyboard-drifter/forza-keyboard-pedals.git
cd forza-keyboard-pedals
pip install -r requirements.txt
```

`vgamepad` installs the [ViGEmBus](https://github.com/nefarius/ViGEmBus) virtual controller driver — confirm its installer window.

**2. Set up the game** (one time):

| Where | Setting |
|---|---|
| Difficulty → Transmission | **Manual with Clutch** |
| Settings → HUD and Gameplay → Data Out | **On**, IP `127.0.0.1`, port `5300` |
| Controls → keyboard layout | Move Accelerate, Brake, Shift Up/Down, Handbrake, Clutch **off** ↑ ↓ E Q Space Left Alt (e.g. to F5–F10). Keep Left Shift free. **Leave steering on ← →.** |
| Controls → controller layout | Defaults (LB clutch, B shift up, X shift down, A handbrake) |
| Windows → Accessibility → Keyboard → Sticky keys | Turn **off** the keyboard shortcut (5× Shift pops a dialog mid-drift) |

**3. Play:** run `start.bat` (or `python forza_keyboard_pedals.py`) **before** the game and keep the window open.

| Key | Action |
|:---:|---|
| ↑ | Gas |
| ↓ / Left Shift | Brake |
| ← → | Steering (game's own keyboard input, untouched) |
| E / Q | Shift up / down (auto-clutch) |
| Left Alt | Clutch (clutch kicks) |
| Space | Handbrake |
| F12 | Pause / resume |

> 💡 If the game shows *"Controller disconnected"* after you restart the tool, just press **Space**.

## 🧠 How it works

```mermaid
flowchart LR
    K[⌨️ Keyboard<br/>↑ ↓ E Q Alt Space] --> P[Forza Keyboard Pedals]
    T[📡 Forza Data Out<br/>rpm · gear · speed · wheel speed · car id] --> P
    P -->|RT / LT / LB / A / B / X| V[🎮 Virtual Xbox pad<br/>ViGEmBus]
    V --> G[🏎️ Forza Horizon]
    K2[⌨️ ← → steering] --> G
```

- Keys are polled at ~250 Hz and mapped to triggers and buttons of a virtual X360 pad via [vgamepad](https://github.com/yannbouteiller/vgamepad).
- Forza's UDP telemetry tells the tool what the engine is doing. Learned gear ratio × driven-wheel speed = target rpm for a downshift. Idle rpm, the real rev limiter and speed decide when to hold and when to drop the clutch.
- Telemetry is forwarded to port `5301`, so you can watch it live with `tools/telemetry_viewer.py 5301`.

<details>
<summary><b>What we learned about Forza's clutch logic</b> (for the curious)</summary>

- On *Manual with Clutch*, Forza takes the clutch over whenever revs drop near idle, when the handbrake is pulled without clutch, and when gas + brake arrive together at a standstill. It gives it back slowly (~1 s). Pressing the clutch *after* that does not help — it must already be held. That is what the anti-stall does.
- Mixing devices (handbrake from keyboard, gas from pad) also caused a second of dead throttle — so every pedal goes through the pad.
- The real rev limiter is ~90% of the max rpm reported in telemetry.
- Telemetry offsets: [docs/TELEMETRY_RU.md](docs/TELEMETRY_RU.md).
</details>

## ❓ FAQ

<details>
<summary><b>Will I get banned?</b></summary>

This is an input remapper — it only presses virtual controller buttons, like DS4Windows or Steam Input. It does not touch game memory or files. Still, Playground Games does not endorse third-party tools, so use it at your own risk, especially online.
</details>

<details>
<summary><b>Does it work without telemetry?</b></summary>

Yes — gas + brake, auto-clutch shifts, handbrake and clutch work. The smart features (rev-matching, anti-stall, burnout launch) need Data Out.
</details>

<details>
<summary><b>Can I change the keys?</b></summary>

Yes — all keys, thresholds and timings are constants at the top of `forza_keyboard_pedals.py` (Windows virtual-key codes).
</details>

<details>
<summary><b>Forza Horizon 4 / 5?</b></summary>

They use the same telemetry format, so it should work. Only FH6 is tested — reports welcome.
</details>

<details>
<summary><b>Why not partial brake (e.g. 20%)?</b></summary>

Possible, but drifters testing this preferred full 100% inputs plus the brake-while-gas combo. Open an issue if you want it as an option.
</details>

## 🗺️ Roadmap

- [ ] Config file instead of constants
- [ ] Optional partial brake key
- [ ] Tray icon / auto-start with the game
- [ ] Confirmed FH4 / FH5 support

## 🤝 Contributing

Issues and PRs are welcome. When reporting a problem, attach the tool's console log around the moment (it prints timestamps) and say what you did — car, gear, what you pressed.

## ⚠️ Disclaimer

Not affiliated with Microsoft, Xbox Game Studios, Turn 10 or Playground Games. Forza Horizon is a trademark of Microsoft. Use at your own risk.

## 📄 License

[MIT](LICENSE)

---

## 🇷🇺 По-русски

**Езди в Forza Horizon на клавиатуре как на руле.** Газ и тормоз одновременно, бёрнаут, клатч-кик и перегазовка — без руля и геймпада.

**Проблема.** С клавиатуры игра обнуляет газ, как только нажат тормоз. Нельзя подтормаживать в парном дрифте, не получается бёрнаут, после разворота или ручника газ «мёртвый» целую секунду.

**Решение.** Утилита превращает клавиатуру в виртуальный геймпад Xbox — только для педалей, сцепления, ручника и передач. Руль остаётся клавиатурным, с родным сглаживанием игры.

**Что умеет:** газ + тормоз вместе (второй тормоз на левом Shift), автосцепление на E/Q, умная перегазовка с памятью передач для каждой машины, защита от «мёртвого газа», подброс сцеплением, режим бёрнаута, чистый ручник.

**Установка:** Python 3.10+, `pip install -r requirements.txt` (поставит драйвер ViGEmBus). В игре: коробка «Ручная со сцеплением», Data Out `127.0.0.1:5300`, в раскладке клавиатуры убрать газ, тормоз, передачи, ручник и сцепление со стрелок, E, Q, Пробела и левого Alt (руль ← → оставить). В Windows отключить сочетание клавиш «Залипание клавиш».

**Запуск:** `start.bat` до игры, окно не закрывать. Если игра пишет «Геймпад отключён» — нажми Пробел.

Использование — на свой риск: Forza официально не одобряет сторонние программы.
