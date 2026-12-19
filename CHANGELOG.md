# Changelog

## 1.0.2 — 2026-12-19
- **No more micro-stutter.** Forza drops a frame every time it flips between keyboard and pad input, so every key press while a trigger was held caused a hitch. While driving, the driving keys are now hidden from the game (low-level keyboard hook) and steering goes to the pad's left stick. Measured in a drift session: 208 → 33 hitches per minute, key presses no longer cause them.
- Steering feels like keyboard steering: the stick goes straight to full lock / centre and the game smooths it itself. The game's stick deadzone is compensated.
- **F11** switches back to the game's own keyboard steering. Alt+Tab still works.

## 1.0.1 — 2026-12-20
- Renamed to **Keyboard Drift Tool** (`keyboard_drift_tool.py`)
- Keys are ignored while another window is in front — no stray inputs in Forza while you alt-tab
- Full Russian README (`README.ru.md`) with a language switch

## 1.0.0 — 2026-12-20
First public release (as Forza Keyboard Pedals).
- Gas + brake together through a virtual Xbox pad; steering stays on the keyboard
- Second brake key (Left Shift)
- Auto-clutch shifts with throttle cut on upshifts
- Rev-matched downshifts from live telemetry, gear ratios saved per car
- Anti-stall (beats Forza's ~1 s clutch takeover), bog clutch kick
- Burnout mode from a standstill
- Clutch-first handbrake
- Tools: telemetry viewer, keyboard ghosting test
