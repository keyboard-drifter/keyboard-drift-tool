"""Shows what Forza Horizon actually receives for throttle/brake/handbrake/steer.

Reads the game's "Data Out" UDP telemetry (enable it in game settings,
IP 127.0.0.1, port 5300). Press Ctrl+C to exit.
"""
import socket
import struct
import sys
import time

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5300
# Forza Horizon 4/5 "dash" layout: inputs live at these byte offsets.
OFF_ACCEL, OFF_BRAKE, OFF_CLUTCH, OFF_HAND, OFF_GEAR, OFF_STEER = 315, 316, 317, 318, 319, 320


def bar(v, width=20):
    n = round(v / 255 * width)
    return "#" * n + "." * (width - n)


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", PORT))
    sock.settimeout(3)
    print(f"Listening on 127.0.0.1:{PORT} ... drive in game. Ctrl+C to exit.")
    both_max = 0
    sizes = set()
    while True:
        try:
            data, _ = sock.recvfrom(2048)
        except socket.timeout:
            print("\rno data yet - is Data Out on (127.0.0.1 : 5300)?          ", end="")
            continue
        if len(data) not in sizes:
            sizes.add(len(data))
            print(f"\npacket size: {len(data)} bytes")
        if len(data) <= OFF_STEER:
            print(f"\rshort packet ({len(data)} bytes), last bytes: {list(data[-12:])}", end="")
            continue
        acc, brk, clu, hb, gear = data[OFF_ACCEL], data[OFF_BRAKE], data[OFF_CLUTCH], data[OFF_HAND], data[OFF_GEAR]
        steer = struct.unpack_from("b", data, OFF_STEER)[0]
        if acc > 0 and brk > 0:
            both_max = max(both_max, min(acc, brk))
        state = ("GAS" if acc else "---", "BRAKE" if brk else "-----", "HB" if hb else "--",
                 "CL" if clu else "--", gear)
        if state != getattr(main, "last", None):
            main.last = state
            speed = struct.unpack_from("<f", data, 256)[0] * 3.6 if len(data) >= 260 else -1
            rpm = struct.unpack_from("<f", data, 16)[0]
            print(f"{time.strftime('%H:%M:%S')}  GAS {acc:3d}  BRAKE {brk:3d}  HB {hb:3d}  CL {clu:3d}  "
                  f"rpm {rpm:5.0f}  gear {gear}  "
                  f"speed {speed:5.0f} km/h  "
                  f"| together seen: {'YES' if both_max else 'no'}")
            sys.stdout.flush()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nbye")
