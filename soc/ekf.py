import argparse
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from pathlib import Path

COLS = ["ms", "v1", "v2", "current", "temp", "flags", "soc_cc"]
MAX_GAP_FACTOR = 10  # interval > 10x nominal is treated as a logging gap
FLAG_SENSOR = 1 << 6      # firmware flag bit 6: sensor fault
INVALID_VALUE = -99.0     # firmware stand-in printed for an unreadable value


def sensor_fault_rows(df: pd.DataFrame) -> pd.Series:
    """Identify sensor faults and invalid flag values."""

    flag_values = df["flags"].to_numpy(dtype=float)

    valid_flags = (
        np.isfinite(flag_values)
        & (flag_values >= 0)
        & np.isclose(flag_values, np.round(flag_values))
    )

    flagged = np.zeros(len(df), dtype=bool)

    flagged[valid_flags] = (
        np.round(flag_values[valid_flags]).astype(np.int64)
        & FLAG_SENSOR
    ) != 0

    invalid_flags = ~valid_flags

    sentinel = (
        df[["v1", "v2", "current", "temp"]]
        <= INVALID_VALUE + 0.5
    ).any(axis=1).to_numpy()

    return pd.Series(
        flagged | invalid_flags | sentinel,
        index=df.index
    )

# PLACEHOLDER OCV-SoC curve for NMC. Replace with measured points for your cell.
SOC_PTS = np.array([0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100]) / 100.0
OCV_PTS = np.array([3.00, 3.45, 3.55, 3.63, 3.70, 3.76, 3.82, 3.90, 3.98, 4.06, 4.18])


def ocv(s: float) -> float:
    return float(np.interp(np.clip(s, 0.0, 1.0), SOC_PTS, OCV_PTS))


def docv(s: float, d: float = 0.01) -> float:
    """dOCV/dSoC by central difference. SoC is clamped first so hi > lo always holds."""
    s = float(np.clip(s, 0.0, 1.0))
    lo, hi = max(s - d, 0.0), min(s + d, 1.0)
    return (ocv(hi) - ocv(lo)) / (hi - lo)


class EKF:
    """
    1-RC equivalent-circuit EKF for the SoC of ONE cell.

    State x = [SoC (0-1), V_rc (V)].  Terminal voltage model: v = OCV(SoC) - R0*i - V_rc.
    Current: + = discharge.  step() returns SoC as a FRACTION (0-1).

    The sample interval may change from step to step: pass dt= to step(). That updates
    self.dt and the RC decay factor self.a together, and scales the process noise.

    NOTE: OCV curve and R0/R1/C1/noise values are placeholders until calibrated, so any
    accuracy you see is simulation performance, not validated real-battery accuracy.
    """

    def __init__(self, soc0: float, q_ah: float, r0: float, r1: float, c1: float, dt: float):
        values = [soc0, q_ah, r0, r1, c1, dt]
        if not all(np.isfinite(x) for x in values):
            raise ValueError("All EKF parameters must be finite.")
        if not 0.0 <= soc0 <= 1.0:
            raise ValueError("soc0 must be in [0, 1]")
        if q_ah <= 0 or r1 <= 0 or c1 <= 0 or dt <= 0 or r0 < 0:
            raise ValueError("q_ah, r1, c1, dt must be > 0 and r0 >= 0")

        self.x = np.array([soc0, 0.0])
        self.P = np.diag([0.05, 0.01])
        self.Qn = np.diag([1e-7, 1e-5])   # process noise PER NOMINAL STEP (scaled by dt/dt_nominal)
        self.Rn = 1e-3                     # measurement noise variance (V^2)
        self.q_ah = q_ah
        self.r0 = r0
        self.r1 = r1
        self.c1 = c1
        self.dt_nominal = dt
        self._set_dt(dt)

    def _set_dt(self, dt: float):
        """Keep dt and the RC decay factor consistent."""
        self.dt = dt
        self.a = float(np.exp(-dt / (self.r1 * self.c1)))

    def step(self, i: float, v: float, dt: float = None) -> float:
        """i in A (+ = discharge), v = terminal voltage of the modelled cell (V),
        dt = seconds since the previous sample (optional; default: current self.dt).
        Returns SoC as a fraction (0-1)."""
        if dt is not None and dt != self.dt:
            if not (np.isfinite(dt) and dt > 0):
                raise ValueError(f"dt must be a finite positive number, got {dt}")
            self._set_dt(dt)
        if not (np.isfinite(i) and np.isfinite(v)):
            raise ValueError("current and voltage must be finite")

        soc, vrc = self.x

        # ---- predict
        soc_p = soc - i * self.dt / (3600.0 * self.q_ah)
        vrc_p = self.a * vrc + self.r1 * (1.0 - self.a) * i
        F = np.diag([1.0, self.a])
        Q = self.Qn * (self.dt / self.dt_nominal)
        self.x = np.array([soc_p, vrc_p])
        self.P = F @ self.P @ F.T + Q

        # ---- update
        H = np.array([[docv(soc_p), -1.0]])
        y_hat = ocv(soc_p) - self.r0 * i - vrc_p
        S = float((H @ self.P @ H.T)[0, 0]) + self.Rn
        K = (self.P @ H.T) / S                                   # (2, 1)
        self.x = self.x + K.ravel() * (v - y_hat)
        self.x[0] = np.clip(self.x[0], 0.0, 1.0)

        # Joseph form keeps P symmetric positive semi-definite
        A = np.eye(2) - K @ H
        self.P = A @ self.P @ A.T + K @ K.T * self.Rn
        self.P = 0.5 * (self.P + self.P.T)
        return float(self.x[0])


# ---------------------------------------------------------------- standalone runner
def read_log(csv_path: str) -> pd.DataFrame:
    """Read a log with or without a header row."""
    with open(csv_path, "r", encoding="utf-8-sig") as f:
        first = f.readline().strip().split(",")
    try:
        float(first[0])
        df = pd.read_csv(csv_path, names=COLS, header=None)
    except ValueError:
        df = pd.read_csv(csv_path, header=0)
        df.columns = [c.strip().lower() for c in df.columns]
        if not set(COLS) <= set(df.columns):
            if df.shape[1] != len(COLS):
                raise ValueError(f"Expected columns {COLS}, found {list(df.columns)}")
            print(f"Header not recognised; assuming column order {COLS}")
            df.columns = COLS
        df = df[COLS]
    return df.apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna().reset_index(drop=True)


def run_on_csv(csv_path: str, soc0: float = 0.80, q_ah: float = 2.5, r0: float = 0.05,
               r1: float = 0.03, c1: float = 500.0, cell: int = 1, out_dir: Path = None):
    df = read_log(csv_path)
    if df.empty:
        raise ValueError("No valid rows in log")

    # Drop duplicate / backwards timestamps
    ms = df["ms"].to_numpy()
    keep = ms > np.r_[-np.inf, np.maximum.accumulate(ms)[:-1]]

    if (~keep).any():
        print(f"Dropped {int((~keep).sum())} duplicate/backwards-timestamp rows")

    full = df[keep].reset_index(drop=True)

    # Identify sensor-fault rows
    bad = sensor_fault_rows(full)
    if bad.any():
        print(f"{int(bad.sum())} sensor-fault row(s) excluded from the EKF")

    valid = ~bad.to_numpy()

    if not valid.any():
        raise ValueError("No sensor-valid rows in log")

    # Calculate nominal dt using adjacent sensor-valid samples only
    ms = full["ms"].to_numpy(dtype=float)
    raw_intervals = np.diff(ms) / 1000.0

    adjacent_valid = valid[1:] & valid[:-1]
    valid_intervals = raw_intervals[adjacent_valid]
    valid_intervals = valid_intervals[
        np.isfinite(valid_intervals) & (valid_intervals > 0)
    ]

    nominal = float(np.median(valid_intervals)) if len(valid_intervals) else 0.1

    # Prepare EKF output; fault rows remain NaN
    soc_ekf = np.full(len(full), np.nan)

    v = full["v1" if cell == 1 else "v2"].to_numpy(dtype=float)
    cur = full["current"].to_numpy(dtype=float)

    ekf = None
    gap_count = 0
    restart_soc = soc0

    for k in range(len(full)):

        # Never process sensor-fault rows
        if bad.iloc[k]:
            if ekf is not None:
                restart_soc = float(ekf.x[0])
            ekf = None
            continue

        # First valid row, or first valid row after a fault:
        # reinitialize EKF instead of integrating across the fault interval
        if k == 0 or bad.iloc[k - 1]:
            ekf = EKF(
                soc0=restart_soc,
                q_ah=q_ah,
                r0=r0,
                r1=r1,
                c1=c1,
                dt=nominal
            )
            soc_ekf[k] = restart_soc * 100.0
            continue

        # Calculate interval from consecutive original rows
        dt_raw = (ms[k] - ms[k - 1]) / 1000.0

        if dt_raw > MAX_GAP_FACTOR * nominal:
            gap_count += 1

            ekf = EKF(
                soc0=restart_soc,
                q_ah=q_ah,
                r0=r0,
                r1=r1,
                c1=c1,
                dt=nominal
            )

            soc_ekf[k] = restart_soc * 100.0
            continue
        else:
            dt_step = dt_raw

        soc_ekf[k] = ekf.step(
            float(cur[k]),
            float(v[k]),
            dt=float(dt_step)
        ) * 100.0
        restart_soc = float(ekf.x[0])
    if gap_count:
        print(
            f"{gap_count} logging gap(s): "
            "EKF reinitialized using the last SoC estimate"
        )
    full["soc_ekf"] = soc_ekf
    full["sensor_fault"] = bad.to_numpy()

    out_dir = Path(out_dir) if out_dir else Path(__file__).resolve().parent.parent / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    t_s = (full["ms"] - full["ms"].iloc[0]) / 1000.0
    plt.figure(figsize=(10, 5))
    plt.plot(t_s, full["soc_cc"], label="Coulomb Counting (%)", linestyle="--")
    plt.plot(t_s, full["soc_ekf"], label=f"EKF Cell {cell} (init={soc0 * 100:.0f}%)", linewidth=2)
    plt.xlabel("Time (s)")
    plt.ylabel("SoC (%)")
    plt.title("EKF vs. Coulomb Counting SoC (placeholder OCV/parameters)")
    plt.legend()
    plt.grid(True)
    plt.tight_layout()
    out = out_dir / "ekf_vs_cc.png"
    plt.savefig(out, dpi=150)
    plt.close()
    print(f"Saved {out}")
    return full


if __name__ == "__main__":
    base = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Run the SoC EKF on a CSV log")
    ap.add_argument("csv", nargs="?", default=str(base / "data" / "run1.csv"))
    ap.add_argument("--soc0", type=float, default=0.80)
    ap.add_argument("--q-ah", type=float, default=2.5)
    ap.add_argument("--r0", type=float, default=0.05)
    ap.add_argument("--r1", type=float, default=0.03)
    ap.add_argument("--c1", type=float, default=500.0)
    ap.add_argument("--cell", type=int, choices=(1, 2), default=1)
    a = ap.parse_args()
    if not Path(a.csv).exists():
        print(f"No data found at {a.csv}. Log data first with dashboard/logger.py.")
    else:
        run_on_csv(a.csv, a.soc0, a.q_ah, a.r0, a.r1, a.c1, a.cell)