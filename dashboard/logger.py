import argparse
import csv
import math
import os
import sys
import time
from pathlib import Path

try:
    import serial
except ImportError:
    sys.exit("pyserial is required: pip install pyserial")

NCOLS = 7  # ms, v1, v2, current, temp, flags, soc_cc


def parse_row(line: str):
    """Return the 7 fields if the line is a valid BMS sample, else None."""
    parts = [p.strip() for p in line.split(",")]

    if len(parts) != NCOLS:
        return None

    try:
        vals = [float(p) for p in parts]
    except ValueError:
        return None

    if not all(math.isfinite(v) for v in vals):
        return None

    ms, v1, v2, current, temp, flags, soc_cc = vals

    if ms < 0:
        return None

    if not flags.is_integer() or not 0 <= flags <= 127:
        return None

    if not 0.0 <= soc_cc <= 100.0:
        return None

    return parts

def list_ports_hint():
    try:
        from serial.tools import list_ports
        ports = [p.device for p in list_ports.comports()]
        return f"Available ports: {', '.join(ports)}" if ports else "No serial ports detected."
    except Exception:
        return ""


def ends_without_newline(path: Path) -> bool:
    """True if an existing file's last byte is not a line break (e.g. last run killed mid-write)."""
    if not path.exists() or path.stat().st_size == 0:
        return False
    with open(path, "rb") as f:
        f.seek(-1, os.SEEK_END)
        return f.read(1) not in (b"\n", b"\r")


def log(port, baud, out_path: Path, overwrite=False, retry_delay=2.0, max_retries=0, idle_warn_s=10.0):
    """Log until Ctrl+C. Reconnects if the device is missing at start or unplugged later.
    max_retries = 0 means retry forever. Returns (rows_written, lines_skipped)."""
    retry_delay = max(0.0, retry_delay)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    needs_nl = (not overwrite) and ends_without_newline(out_path)
    rows = skipped = 0
    attempts = 0
    ser = None

    # "a" keeps earlier sessions; "w" starts a clean file.
    with open(out_path, "w" if overwrite else "a", newline="") as f:
        if needs_nl:
            f.write("\n")
        w = csv.writer(f, lineterminator="\n")
        try:
            while True:
                # ---- (re)connect
                try:
                    ser = serial.Serial(port, baud, timeout=1)
                except (serial.SerialException, OSError) as e:
                    attempts += 1
                    print(f"Cannot open {port}: {e}. {list_ports_hint()}")
                    if max_retries and attempts >= max_retries:
                        raise SystemExit(f"Giving up after {attempts} attempts.")
                    print(f"Retrying in {retry_delay:g} s (Ctrl+C to quit)...")
                    time.sleep(retry_delay)
                    continue
                attempts = 0
                print(f"Connected to {port}. Logging at {baud} baud -> {out_path}")
                last_data = time.monotonic()
                warned = False

                # ---- read until the device goes away
                while True:
                    try:
                        raw = ser.readline()
                    except (serial.SerialException, OSError) as e:
                        print(f"Serial device lost ({e}). Reconnecting...")
                        break

                    if raw and not raw.endswith((b"\n", b"\r")):
                        skipped += 1  # timed-out partial line
                    else:
                        row = parse_row(raw.decode(errors="ignore").strip()) if raw else None
                        if row:
                            w.writerow(row)
                            f.flush()
                            rows += 1
                            last_data = time.monotonic()
                            warned = False
                        elif raw:
                            skipped += 1

                    # runs every iteration, so garbage data can't suppress it
                    if not warned and time.monotonic() - last_data > idle_warn_s:
                        print(f"No valid data for {idle_warn_s:g} s; check the device and baud rate.")
                        warned = True

                try:
                    ser.close()
                except Exception:
                    pass
                ser = None
                time.sleep(retry_delay)
        except KeyboardInterrupt:
            print("\nStopped by user.")
        finally:
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    pass
            print(f"Wrote {rows} rows ({skipped} non-data lines skipped) to {out_path}")
    return rows, skipped


def main():
    default_out = Path(__file__).resolve().parent.parent / "data" / "run1.csv"
    ap = argparse.ArgumentParser(description="Log BMS serial data to CSV (7 columns, no header)")
    ap.add_argument("port", nargs="?", default="COM5", help="Serial port (default: COM5)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--out", type=Path, default=default_out)
    ap.add_argument("--overwrite", action="store_true",
                    help="Start a fresh file instead of appending to earlier sessions")
    ap.add_argument("--retry-delay", type=float, default=2.0, help="Seconds between reconnect attempts")
    ap.add_argument("--max-retries", type=int, default=0,
                    help="Consecutive failed connection attempts before giving up (0 = forever)")
    a = ap.parse_args()
    if a.baud <= 0 or a.retry_delay < 0 or a.max_retries < 0:
        ap.error("--baud must be > 0; --retry-delay and --max-retries must be >= 0")
    mode = "OVERWRITING" if a.overwrite else "appending to"
    print(f"{mode} {a.out}")
    log(a.port, a.baud, a.out, a.overwrite, a.retry_delay, a.max_retries)


if __name__ == "__main__":
    main()