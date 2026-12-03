import sys
import math
import argparse
import inspect
from collections import deque
from pathlib import Path
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from soc.ekf import EKF
from soh.soh_rul_pipeline import load_dataset, nominal_capacity, find_eol_cycle, true_rul

COLS = ["ms", "v1", "v2", "current", "temp", "flags", "soc_cc"]
STORE_COLS = COLS + ["t_s", "dt_s", "gap", "soc_ekf", "fault"]
BOOL_COLS = ("gap", "fault")

FLAG_NAMES = {
    0: "OV",
    1: "UV",
    2: "OC",
    3: "OT",
    4: "UT",
    5: "BAL",
    6: "SENSOR",
}

FLAG_SENSOR_BIT = 1 << 6   # firmware flag bit 6: sensor fault
INVALID_VALUE = -99.0      # firmware stand-in printed for an unreadable value

DEFAULT_DT = 0.1        # s, only used before any real interval has been seen
MAX_GAP_FACTOR = 10     # interval > 10x nominal is a logging gap
MIN_DT_SAMPLES = 5      # intervals needed before gap detection is trusted
RESET_RUN = 20          # this many consecutive backwards timestamps = logger restarted
MIN_SOC_SPAN = 0.20     # min EKF SoC swing (fraction) for the preliminary estimate
I_MIN_FRAC = 0.02       # |I| must exceed C/50 to count as charge/discharge
WARMUP_S = 30.0         # ignore EKF convergence transient
HEAD_BYTES = 64         # file fingerprint used to detect a replaced log


def decode_flags(mask: int) -> str:
    active = [name for bit, name in FLAG_NAMES.items() if mask & (1 << bit)]
    return ", ".join(active) if active else "OK"


# ------------------------------------------------ NASA dataset reference
def nasa_reference(cells: dict, is_real: bool, cell_id: str, ref_cycle: int = None) -> str:
    """SoH/RUL of a *dataset* cell. Reference data only, NOT the live battery."""
    cap = cells[cell_id]
    n = len(cap)
    if n == 0:
        return f"Reference cell {cell_id} has no cycles"
    cur = n if ref_cycle is None else int(min(max(ref_cycle, 1), n))  # 1-based
    nominal = nominal_capacity(cap)
    soh = float(cap[cur - 1] / nominal * 100.0)
    eol = find_eol_cycle(cap, nominal)
    rul = true_rul(eol, cur)

    if eol is None:
        rul_txt = "EOL not reached"
    elif rul > 0:
        rul_txt = f"RUL {rul} cyc (EOL @ cycle {eol})"
    else:
        rul_txt = f"EOL passed (cycle {eol})"

    src = "NASA" if is_real else "Synthetic"
    return f"{src} ref {cell_id} @ cycle {cur}: SoH {soh:.1f}% | {rul_txt}"


# ------------------------------------------------ incremental log reader + EKF
class LogTracker:
    """
    Reads only new bytes of the CSV and runs the EKF only on new rows.
    Samples live in growing numpy arrays, so a refresh never rebuilds a DataFrame.

    Timing rules (applied per sample):
      * first sample          -> stored, EKF NOT stepped (no previous sample, no interval)
      * duplicate/backwards ms -> row dropped (counted), not processed
      * RESET_RUN consecutive increasing-but-earlier rows -> logger restart = NEW SESSION:
        EKF re-created from soc0, timing history cleared, the buffered rows replayed as the
        new session's first samples; capacity estimates then use the new session only
      * interval > MAX_GAP_FACTOR x nominal -> flagged as gap; not integrated into Ah

    Sensor-fault rows (flag bit 6 set, or any measurement equal to the firmware's -99
    stand-in):
      * the row is KEPT (flags, soc_cc, timestamp, and every valid reading) and marked in the
        `fault` column; the CSV on disk is never modified
      * unreadable values (-99) are stored as NaN so they plot as gaps, never as measurements
      * the EKF is NOT stepped; its SoC is held at the last good value
      * the first good row after a fault is treated like a logging gap: the EKF steps with the
        nominal dt and that interval is not integrated into Ah
      * fault rows are excluded from the capacity estimates
    """

    def __init__(self, csv_path: Path, q_ah, r0, r1, c1, soc0, ekf_cell, invert_current):
        self.path = csv_path
        self.ekf_kwargs = dict(q_ah=q_ah, r0=r0, r1=r1, c1=c1)
        self.soc0 = soc0
        self.v_col = "v1" if ekf_cell == 1 else "v2"
        self.sign = -1.0 if invert_current else 1.0
        self.restarts = 0           # survives reset()
        self.reset()

    def reset(self):
        self.offset = 0
        self.col_order = None
        self._head = b""
        self._arr = {}
        self.n = 0
        self._cap = 0
        self.ekf = None
        self.dt_ref = DEFAULT_DT
        self._dts = deque(maxlen=500)
        self._dt_n = 0
        self.last_ms = None
        self.t_last = 0.0
        self.last_soc = None
        self._pending = []          # backwards-timestamp rows that may start a new session
        self._t_gap = 0.0           # time-axis step to apply to the next session's first row
        self.session_starts = []    # row index where each logger-restart session begins
        self.logger_restarts = 0
        self.last_flag = None
        self.flag_changes = []      # k where flags[k+1] != flags[k]
        self.bad_lines = 0
        self.dropped = 0            # duplicate / backwards timestamps
        self.gaps = 0
        self.fault_rows = 0         # sensor-fault rows kept but kept out of the EKF
        self._after_fault = False   # EKF was not stepped across the preceding fault row(s)

    # --- storage
    def col(self, name: str) -> np.ndarray:
        if self.n == 0:
            return np.empty(0)
        return self._arr[name][: self.n]

    def _append(self, cols: dict):
        m = len(cols["ms"])
        if m == 0:
            return
        if self.n + m > self._cap:
            newcap = max(self._cap * 2, self.n + m, 4096)
            for name in STORE_COLS:
                a = np.empty(newcap, dtype=bool if name in BOOL_COLS else float)
                if name in self._arr:
                    a[: self.n] = self._arr[name][: self.n]
                self._arr[name] = a
            self._cap = newcap
        for name in STORE_COLS:
            self._arr[name][self.n: self.n + m] = cols[name]
        self.n += m

    # --- parsing: header or headerless
    def _parse(self, text: str) -> np.ndarray:
        rows = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = [p.strip() for p in line.split(",")]
            if len(parts) != len(COLS):
                self.bad_lines += 1
                continue
            if self.col_order is None:
                try:
                    float(parts[0])
                    self.col_order = list(range(len(COLS)))      # headerless
                except ValueError:                                 # header line
                    names = [p.lower() for p in parts]
                    if set(COLS) <= set(names):
                        self.col_order = [names.index(c) for c in COLS]
                    else:
                        print(f"Header {parts} not recognised; assuming column order {COLS}")
                        self.col_order = list(range(len(COLS)))
                    continue
            try:
                rows.append([float(parts[k]) for k in self.col_order])
            except ValueError:
                self.bad_lines += 1
        if not rows:
            return np.empty((0, len(COLS)))
        arr = np.asarray(rows, dtype=float)
        valid_flags = np.isclose(arr[:, 5], np.round(arr[:, 5]))
        ok = np.isfinite(arr).all(axis=1) & valid_flags
        self.bad_lines += int((~ok).sum())
        return arr[ok]

    # --- EKF stepping with the real per-sample dt
    def _init_step(self):
        try:
            params = inspect.signature(self.ekf.step).parameters
        except (TypeError, ValueError):
            params = {}
        self._dt_kw = "dt" in params
        self._dt_attr = hasattr(self.ekf, "dt")
        if not (self._dt_kw or self._dt_attr):
            print("WARNING: EKF exposes neither step(dt=...) nor a .dt attribute; "
                  "it keeps the dt it was constructed with.")

    def _step(self, i, v, dt):
        if self._dt_kw:
            return self.ekf.step(i, v, dt=dt)
        if self._dt_attr:
            self.ekf.dt = dt
        return self.ekf.step(i, v)

    def _process(self, arr: np.ndarray) -> bool:
        out = {name: [] for name in STORE_COLS}
        for row in arr:
            self._ingest(row, out)
        self._append(out)
        return len(out["ms"]) > 0

    def _begin_session(self, out: dict):
        """Logger restart confirmed: a NEW session. Nothing from the old one may leak in."""
        self.logger_restarts += 1
        self.session_starts.append(self.n + len(out["ms"]))   # index of the new session's first row
        self._t_gap = self.dt_ref       # real elapsed time is unknown: advance the axis by one nominal step
        self.ekf = None                 # re-created from soc0 on the new session's first real interval
        self.last_soc = None            # first row of the session shows soc0
        self.last_ms = None
        self._dts.clear()               # timing history reset
        self._dt_n = 0
        self.dt_ref = DEFAULT_DT
        self.last_flag = None
        self._after_fault = False

    def _ingest(self, row, out: dict):
        ms, v1, v2, cur, temp, flags, soc_cc = row

        # Sensor-fault row: firmware flag bit 6, or its -99 stand-in in any measurement.
        # Checked on the RAW values, before any sign flip. The flag can lag the first bad rows
        # of a fault, so the sentinel check is needed as well.
        sentinel = min(v1, v2, cur, temp) <= INVALID_VALUE + 0.5
        fault = bool(sentinel or (int(flags) & FLAG_SENSOR_BIT))
        # Unreadable values are stored as NaN (the CSV on disk keeps the raw -99).
        v1, v2, cur, temp = (np.nan if x <= INVALID_VALUE + 0.5 else x for x in (v1, v2, cur, temp))
        cur = cur * self.sign

        resync = False
        gap = False
        dt_step = 0.0

        if self.last_ms is None:                           # first sample of a session
            resync, dt_t = True, self._t_gap
            gap = self._t_gap > 0                          # a session boundary breaks Ah integration
            self._t_gap = 0.0
        elif ms <= self.last_ms:
            if ms == self.last_ms:                         # duplicate of the last accepted row
                self.dropped += 1
                return
            if self._pending and ms <= self._pending[-1][0]:   # not a clean increasing sequence
                self.dropped += len(self._pending) + 1
                self._pending = []
                return
            self._pending.append(tuple(row))               # candidate start of a new session (raw row)
            if len(self._pending) >= RESET_RUN:            # sustained -> logger really restarted
                pending, self._pending = self._pending, []
                self._begin_session(out)
                for prow in pending:                       # replay: these rows ARE the new session
                    self._ingest(np.asarray(prow), out)
            return
        else:
            if self._pending:                              # it was an isolated glitch
                self.dropped += len(self._pending)
                self._pending = []
            raw = (ms - self.last_ms) / 1000.0
            if len(self._dts) >= MIN_DT_SAMPLES and raw > MAX_GAP_FACTOR * self.dt_ref:
                gap, dt_t, dt_step = True, raw, self.dt_ref
                self.gaps += 1
            else:
                dt_t, dt_step = raw, raw
                self._dts.append(raw)
                self._dt_n += 1
                if self._dt_n <= 50 or self._dt_n % 50 == 0:
                    self.dt_ref = float(np.median(self._dts))

        held = self.last_soc if self.last_soc is not None else self.soc0 * 100.0
        if fault:                                          # keep the row, never feed the EKF
            soc = held
            dt_store = 0.0
            self._after_fault = True
            self.fault_rows += 1
        elif resync:                                       # no interval -> no EKF step
            soc = held
            dt_store = 0.0
            self._after_fault = False
        else:
            if self._after_fault:                          # EKF skipped the fault rows: treat as a gap
                gap, dt_step = True, self.dt_ref
                self._after_fault = False
            if self.ekf is None:                           # built on the first real interval, from soc0
                self.ekf = EKF(soc0=self.soc0, dt=dt_step, **self.ekf_kwargs)
                self._init_step()
            v = v1 if self.v_col == "v1" else v2
            soc = self._step(float(cur), float(v), float(dt_step)) * 100.0
            dt_store = dt_step
        self.last_soc = soc

        t = self.t_last + dt_t
        idx = self.n + len(out["ms"])
        flag = int(flags)
        if self.last_flag is not None and flag != self.last_flag:
            self.flag_changes.append(idx - 1)
        self.last_flag = flag

        for name, val in zip(STORE_COLS, (ms, v1, v2, cur, temp, flags, soc_cc, t, dt_store, gap, soc, fault)):
            out[name].append(val)
        self.last_ms = ms
        self.t_last = t

    def update(self, final: bool = False) -> bool:
        """Consume newly appended complete lines. final=True also takes a last line with no newline."""
        try:
            size = self.path.stat().st_size
            with open(self.path, "rb") as f:
                head = f.read(HEAD_BYTES)
                replaced = size < self.offset or (
                    self._head and head[: len(self._head)] != self._head)
                if replaced:
                    self.restarts += 1
                    print(f"Log truncated or replaced: EKF restarted from soc0, "
                          f"previous samples discarded (restart #{self.restarts}).")
                    self.reset()
                if len(head) > len(self._head):
                    self._head = head
                if size == self.offset:
                    return False
                f.seek(self.offset)
                chunk = f.read()
        except OSError:
            return False
        end = len(chunk) if (final and not chunk.endswith(b"\n")) else chunk.rfind(b"\n") + 1
        if end <= 0:                    # only a partial line so far
            return False
        self.offset += end
        arr = self._parse(chunk[:end].decode("utf-8-sig", errors="replace"))
        changed = self._process(arr) if len(arr) else False
        if final and self._pending:         # too short to confirm as a new session
            self.dropped += len(self._pending)
            self._pending = []
        return changed


# ------------------------------------------------ capacity estimates
def _runs(mask: np.ndarray):
    edges = np.diff(np.r_[False, mask, False].astype(np.int8))
    return np.flatnonzero(edges == 1), np.flatnonzero(edges == -1) - 1


def estimate_capacity(d: dict, q_rated: float, v_full=None, v_empty=None) -> dict:
    """
    Two different numbers, kept separate:

    cap_ah  PRELIMINARY: Ah / dSoC(EKF) over one discharge run. The EKF propagates SoC
            with the RATED capacity, so this is partly circular; not a validated SoH.
    meas_ah EKF-INDEPENDENT (only if v_full/v_empty are given): Ah delivered in one
            continuous discharge that starts at >= v_full and ends at <= v_empty on the
            limiting (lower) cell. Meaningful only for a low-rate, near-full discharge.

    Sensor-fault rows are never part of a run and never contribute Ah.
    """
    out = {"cap_ah": None, "soh_pct": None, "span_pct": None, "meas_ah": None, "polarity_ok": True}
    t = d["t_s"]
    if len(t) < 3:
        return out
    t = t - t[0]                                     # warm-up is measured from session start
    i, dt, soc = d["current"], d["dt_s"], d["soc_ekf"]
    gap = d["gap"].astype(bool)
    fault = d["fault"].astype(bool)

    with np.errstate(invalid="ignore"):              # current is NaN on fault rows
        seg = 0.5 * (i[1:] + i[:-1]) * dt[1:]        # A*s between samples k and k+1
        seg = np.where(gap[1:] | fault[1:] | fault[:-1], 0.0, seg)

    # polarity sanity check (after warm-up): net discharge should lower EKF SoC
    w = np.flatnonzero(t >= WARMUP_S)
    if len(w) >= 3:
        a, b = w[0], w[-1]
        ah_total = float(seg[a:b].sum()) / 3600.0
        dsoc_total = (soc[a] - soc[b]) / 100.0
        if abs(ah_total) > 0.05 * q_rated and abs(dsoc_total) > 0.05 \
                and np.sign(ah_total) != np.sign(dsoc_total):
            out["polarity_ok"] = False

    with np.errstate(invalid="ignore"):
        discharging = (i > I_MIN_FRAC * q_rated) & ~gap & ~fault

    # preliminary EKF-based estimate (after warm-up)
    best = None
    for s, e in zip(*_runs(discharging & (t >= WARMUP_S))):
        if e <= s:
            continue
        ah = float(seg[s:e].sum()) / 3600.0
        dsoc = (soc[s] - soc[e]) / 100.0
        if ah > 0 and dsoc >= MIN_SOC_SPAN and (best is None or dsoc > best[0]):
            best = (dsoc, ah / dsoc)
    if best is not None:
        out["cap_ah"] = best[1]
        out["soh_pct"] = best[1] / q_rated * 100.0
        out["span_pct"] = best[0] * 100.0

    # EKF-independent measured capacity
    if v_full is not None and v_empty is not None:
        vmin = np.minimum(d["v1"], d["v2"])
        meas = None
        for s, e in zip(*_runs(discharging)):
            if e <= s or vmin[s] < v_full:
                continue
            below = np.flatnonzero(vmin[s:e + 1] <= v_empty)
            if len(below) == 0:
                continue                      # never reached the empty cutoff
            j = s + int(below[0])             # stop at the FIRST crossing of v_empty
            ah = float(seg[s:j].sum()) / 3600.0
            if meas is None or ah > meas:
                meas = ah
        out["meas_ah"] = meas
    return out


# ------------------------------------------------ plotting
def plot_slice(tr: LogTracker, window_s: float, max_points: int) -> dict:
    """O(points drawn) selection: time window via searchsorted, thinning keeps flag changes."""
    n = tr.n
    t = tr.col("t_s")
    lo = int(np.searchsorted(t, t[-1] - window_s)) if window_s > 0 else 0
    if max_points > 0 and n - lo > max_points:
        idx = np.linspace(lo, n - 1, max_points).astype(int)
        fc = np.asarray(tr.flag_changes, dtype=int)
        fc = fc[(fc >= lo) & (fc < n - 1)]
        idx = np.unique(np.r_[idx, fc, fc + 1])
    else:
        idx = np.arange(lo, n)
    s = {name: tr.col(name)[idx] for name in ("t_s", "v1", "v2", "current", "temp", "flags", "soc_cc", "soc_ekf")}
    s["soc_ekf"] = np.where(tr.col("fault")[idx], np.nan, s["soc_ekf"])   # held value is not drawn
    return s


def render_plots(axes, fig, tr: LogTracker, mode, name, ref_text, q_ah, ekf_cell,
                 max_points, window_s, v_full, v_empty):
    for ax in axes.flat:
        ax.clear()

    if tr.n == 0:
        fig.suptitle(f"{mode} {name} — Waiting for data...")
        return

    k = tr.n - 1
    v1, v2 = tr.col("v1")[k], tr.col("v2")[k]
    cur, temp = tr.col("current")[k], tr.col("temp")[k]
    soc_now, status = tr.col("soc_ekf")[k], decode_flags(int(tr.col("flags")[k]))
    held_txt = " (held: sensor fault)" if tr.col("fault")[k] else ""
    dv_mv = abs(v1 - v2) * 1000.0

    s0 = tr.session_starts[-1] if tr.session_starts else 0     # estimates use the CURRENT session only
    est = estimate_capacity({c: tr.col(c)[s0:] for c in ("t_s", "v1", "v2", "current", "dt_s", "soc_ekf", "gap", "fault")},
                            q_ah, v_full, v_empty)

    issues = []
    if tr.fault_rows:
        issues.append(f"{tr.fault_rows} sensor-fault rows excluded from EKF/estimates")
    if tr.gaps:
        issues.append(f"{tr.gaps} gaps")
    if tr.dropped:
        issues.append(f"{tr.dropped} dup/backward rows dropped")
    if tr.bad_lines:
        issues.append(f"{tr.bad_lines} bad lines")
    if tr.restarts:
        issues.append(f"{tr.restarts} file restarts")
    if tr.logger_restarts:
        issues.append(f"{tr.logger_restarts} logger restarts (EKF re-initialised from soc0; estimates use latest session)")
    issue_txt = f" | log issues: {', '.join(issues)}" if issues else ""

    lines = [f"{mode} {name} | V1+V2: {v1 + v2:.2f} V | ΔV: {dv_mv:.0f} mV | I: {cur:.2f} A | "
             f"T: {temp:.1f} °C | EKF SoC (Cell {ekf_cell}): {soc_now:.1f}%{held_txt} | Status: {status}{issue_txt}"]

    if v_full is not None:
        if est["meas_ah"] is not None:
            lines.append(f"Measured capacity (one discharge {v_full:.2f} -> {v_empty:.2f} V, limiting cell): "
                         f"{est['meas_ah']:.2f} Ah (~{est['meas_ah'] / q_ah * 100:.0f}% of {q_ah:.2f} Ah rated)")
        else:
            lines.append(f"Measured capacity: n/a (no single discharge from >={v_full:.2f} V to <={v_empty:.2f} V yet)")

    if est["cap_ah"] is None:
        e_txt = "Prelim. EKF capacity est: n/a (no discharge run with >=20% EKF SoC swing)"
    else:
        e_txt = (f"Prelim. EKF capacity est (relies on rated {q_ah:.2f} Ah; NOT validated SoH): "
                 f"{est['cap_ah']:.2f} Ah, dSoC {est['span_pct']:.0f}%")
        if abs(est["cap_ah"] - q_ah) / q_ah < 0.02:
            e_txt += " [within 2% of rated: may just echo the config]"
    if not est["polarity_ok"]:
        e_txt += " | WARNING: SoC trend contradicts current sign (try --invert-current)"
    lines.append(e_txt)
    lines.append(f"[Dataset reference, not this battery] {ref_text}")
    fig.suptitle("\n".join(lines), fontsize=9, fontweight="bold")

    s = plot_slice(tr, window_s, max_points)
    t = s["t_s"]

    axes[0, 0].plot(t, s["v1"], label="Cell 1 (V)")
    axes[0, 0].plot(t, s["v2"], label="Cell 2 (V)")
    axes[0, 0].set_title("Cell Voltages")
    axes[0, 0].set_ylabel("Voltage (V)")
    axes[0, 0].legend(loc="upper right")
    axes[0, 0].grid(True)

    axes[0, 1].plot(t, s["soc_cc"], label="Coulomb Counting (%)", linestyle="--", color="tab:red")
    axes[0, 1].plot(t, s["soc_ekf"], label=f"EKF SoC, Cell {ekf_cell} (%)", color="tab:blue", linewidth=2)
    axes[0, 1].set_title("State of Charge (SoC)")
    axes[0, 1].set_ylabel("SoC (%)")
    axes[0, 1].legend(loc="upper right")
    axes[0, 1].grid(True)

    axes[1, 0].plot(t, s["current"], label="Current (A)", color="tab:orange")
    axes[1, 0].set_title("Pack Current (+ = Discharge, - = Charge)")
    axes[1, 0].set_xlabel("Time (s)")
    axes[1, 0].set_ylabel("Current (A)")
    axes[1, 0].legend(loc="upper right")
    axes[1, 0].grid(True)

    axes[1, 1].plot(t, s["temp"], label="Temp (°C)", color="tab:green")
    axes[1, 1].step(t, s["flags"], where="post", label="Fault Flags", color="tab:purple")
    axes[1, 1].set_title("Temperature & Fault Flags")
    axes[1, 1].set_xlabel("Time (s)")
    axes[1, 1].set_ylabel("Temp (°C) / Flags")
    axes[1, 1].legend(loc="upper right")
    axes[1, 1].grid(True)

    t_all = tr.col("t_s")                       # dotted line where a new logging session starts
    for idx in tr.session_starts:
        if t[0] <= t_all[idx] <= t[-1]:
            for ax in axes.flat:
                ax.axvline(t_all[idx], color="gray", linestyle=":", linewidth=1)


def main():
    parser = argparse.ArgumentParser(description="Smart BMS 2S Dashboard")
    parser.add_argument("csv", nargs="?", help="CSV file, with or without header (default: data/run1.csv or data/sim_run.csv)")
    parser.add_argument("--live", action="store_true", help="Follow the CSV; only new rows are processed each second")
    parser.add_argument("--q-ah", type=float, default=2.5,
                        help="Rated capacity in Ah (series cells carry the same Ah). The EKF's SoC depends on it")
    parser.add_argument("--r0", type=float, default=0.05, help="Per-cell ohmic resistance R0 (ohm)")
    parser.add_argument("--r1", type=float, default=0.03, help="Per-cell RC resistance R1 (ohm)")
    parser.add_argument("--c1", type=float, default=500.0, help="Per-cell RC capacitance C1 (F)")
    parser.add_argument("--soc0", type=float, default=0.80, help="Initial EKF SoC (0-1)")
    parser.add_argument("--ekf-cell", type=int, choices=(1, 2), default=1,
                        help="Which cell's voltage feeds the EKF (the EKF models ONE cell)")
    parser.add_argument("--invert-current", action="store_true",
                        help="Flip current sign if your logger reports + = charge")
    parser.add_argument("--v-full", type=float, default=None,
                        help="Per-cell 'full' voltage: enables EKF-independent measured capacity (needs --v-empty)")
    parser.add_argument("--v-empty", type=float, default=None,
                        help="Per-cell 'empty' cutoff voltage (needs --v-full)")
    parser.add_argument("--max-points", type=int, default=5000, help="Max points drawn per curve (0 = all)")
    parser.add_argument("--window-s", type=float, default=0.0,
                        help="Plot only the last N seconds (0 = whole log); estimates still use the whole log")
    parser.add_argument("--ref-cell", default="B0018", help="NASA reference cell to display")
    parser.add_argument("--ref-cycle", type=int, default=None,
                        help="Reference cycle for NASA SoH/RUL (default: last cycle)")
    args = parser.parse_args()

    # ---- argument validation
    for flag in ("q_ah", "r0", "r1", "c1"):
        val = getattr(args, flag)
        if not (math.isfinite(val) and val > 0):
            parser.error(f"--{flag.replace('_', '-')} must be a finite positive number (got {val})")
    if not (math.isfinite(args.soc0) and 0.0 <= args.soc0 <= 1.0):
        parser.error("--soc0 must be between 0 and 1")
    if args.max_points < 0 or args.window_s < 0 or not math.isfinite(args.window_s):
        parser.error("--max-points and --window-s must be >= 0")
    if args.ref_cycle is not None and args.ref_cycle < 1:
        parser.error("--ref-cycle must be >= 1 (cycles are 1-based)")
    if (args.v_full is None) != (args.v_empty is None):
        parser.error("--v-full and --v-empty must be given together")
    if args.v_full is not None and not (math.isfinite(args.v_full) and math.isfinite(args.v_empty)
                                        and args.v_full > args.v_empty > 0):
        parser.error("need --v-full > --v-empty > 0")

    data_dir = Path(__file__).resolve().parent.parent / "data"
    if args.csv:
        csv_path = Path(args.csv)
    elif (data_dir / "run1.csv").exists():
        csv_path = data_dir / "run1.csv"
    else:
        csv_path = data_dir / "sim_run.csv"

    if not csv_path.exists():
        print(f"File not found: {csv_path}. Run simulate_bms.py or dashboard/logger.py first.")
        sys.exit(1)

    cells, is_real = load_dataset(data_dir)
    if args.ref_cell not in cells:
        parser.error(f"--ref-cell '{args.ref_cell}' not found. Available: {', '.join(sorted(cells))}")
    ref_text = nasa_reference(cells, is_real, args.ref_cell, args.ref_cycle)

    tracker = LogTracker(csv_path, args.q_ah, args.r0, args.r1, args.c1, args.soc0,
                         args.ekf_cell, args.invert_current)

    fig, axes = plt.subplots(2, 2, figsize=(13, 8), sharex=True)
    fig.canvas.manager.set_window_title(f"Smart BMS 2S Dashboard - {csv_path.name}")

    def draw(mode):
        render_plots(axes, fig, tracker, mode, csv_path.name, ref_text, args.q_ah, args.ekf_cell,
                     args.max_points, args.window_s, args.v_full, args.v_empty)
        plt.tight_layout(rect=[0, 0, 1, 0.88])

    if args.live:
        tracker.update()
        draw("LIVE")

        def on_frame(_n):
            if tracker.update():
                draw("LIVE")

        _anim = FuncAnimation(fig, on_frame, interval=1000, cache_frame_data=False)
        plt.show()
    else:
        tracker.update(final=True)
        draw("LOG")
        plt.show()


if __name__ == "__main__":
    main()