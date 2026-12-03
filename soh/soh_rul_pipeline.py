import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path
from scipy.io import loadmat
from sklearn.linear_model import LinearRegression
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.compose import TransformedTargetRegressor

W = 10            # window length
EOL_SOH = 0.80    # end-of-life threshold
N_REF = 3         # cycles averaged to get the nominal capacity


# ---------------------------------------------------------------- data
def load_nasa_mat(mat_path: Path, cell_id: str) -> np.ndarray:
    """Extract discharge capacity per cycle from a NASA Prognostics .mat file."""
    mat = loadmat(str(mat_path))
    cycles = mat[cell_id][0, 0]["cycle"][0]
    caps = []
    for c in cycles:
        if str(c["type"][0]).strip().lower() == "discharge":
            caps.append(float(c["data"][0, 0]["Capacity"][0, 0]))
    return np.array(caps, dtype=float)


def generate_synthetic_nasa_cells():
    """Fallback degradation curves (Ah) with capacity-regeneration bumps."""
    rng = np.random.default_rng(7)
    specs = {
        "B0005": (168, 1.86, 0.0032),
        "B0006": (168, 2.04, 0.0045),
        "B0007": (168, 1.89, 0.0026),
        "B0018": (132, 1.85, 0.0036),
    }
    cells = {}
    for name, (n, c0, rate) in specs.items():
        k = np.arange(n)
        cap = c0 - rate * k - 1.2e-5 * k ** 2 + rng.normal(0, 0.008, size=n)
        # regeneration: small upward jumps that decay over a few cycles
        for p in rng.choice(np.arange(10, n - 5), size=5, replace=False):
            m = k >= p
            cap[m] += 0.03 * np.exp(-(k[m] - p) / 3.0)
        cells[name] = np.maximum(cap, 0.5)  # low floor so tails are not clipped
    return cells


def load_dataset(data_dir: Path):
    nasa_dir = data_dir / "nasa"
    ids = ["B0005", "B0006", "B0007", "B0018"]
    if nasa_dir.exists() and all((nasa_dir / f"{c}.mat").exists() for c in ids):
        print(f"Loaded real NASA dataset from {nasa_dir}")
        return {c: load_nasa_mat(nasa_dir / f"{c}.mat", c) for c in ids}, True
    print("NASA .mat files not found in data/nasa/ -> using synthetic curves.")
    return generate_synthetic_nasa_cells(), False


# ---------------------------------------------------------- SoH / RUL
def nominal_capacity(cap: np.ndarray) -> float:
    """Mean of the first few cycles: less noisy than cap[0]."""
    return float(np.mean(cap[:N_REF]))


def find_eol_cycle(cap: np.ndarray, nominal: float, eol_soh: float = EOL_SOH):
    """1-based cycle number where SoH first <= eol_soh, or None if never reached."""
    below = np.where(cap / nominal <= eol_soh)[0]
    return int(below[0]) + 1 if len(below) else None


def true_rul(eol_cycle, current_cycle: int):
    """RUL = EOL cycle - current cycle (None if EOL was never observed)."""
    return None if eol_cycle is None else eol_cycle - current_cycle


# ------------------------------------------------------------- models
def make_windows(cap: np.ndarray, w: int = W):
    if len(cap) <= w:
        return np.empty((0, w)), np.empty(0)
    X = np.array([cap[i:i + w] for i in range(len(cap) - w)])
    y = cap[w:]
    return X, y


def build_models():
    return {
        "LinearRegression": make_pipeline(
            StandardScaler(),
            LinearRegression()
        ),
        "MLP": TransformedTargetRegressor(
            regressor=make_pipeline(
                StandardScaler(),
                MLPRegressor(
                    hidden_layer_sizes=(64, 32),
                    max_iter=2000,
                    early_stopping=True,
                    random_state=42
                )
            ),
            transformer=StandardScaler()
        ),
    }


def rollout(model, window: np.ndarray, max_steps: int, stop_cap: float) -> np.ndarray:
    """Recursive forecast: feed predictions back in until capacity <= stop_cap."""
    hist = list(window)
    preds = []
    for _ in range(max_steps):
        delta = model.predict(np.array(hist[-W:])[None, :])[0]  # model predicts change
        nxt = hist[-1] + delta
        preds.append(nxt)
        hist.append(nxt)
        if nxt <= stop_cap:
            break
    return np.array(preds)


def rmse(a, b) -> float:
    return float(np.sqrt(np.mean((np.asarray(a) - np.asarray(b)) ** 2)))


# --------------------------------------------------------------- main
def main():
    base_dir = Path(__file__).resolve().parent.parent
    res_dir = base_dir / "results"
    res_dir.mkdir(parents=True, exist_ok=True)

    cells, is_real = load_dataset(base_dir / "data")
    train_ids, test_id = ["B0005", "B0006", "B0007"], "B0018"

    short = [c for c in train_ids + [test_id] if len(cells[c]) <= W]
    if short:
        raise ValueError(f"Cells {short} have <= {W} cycles; need more than the window length W={W}.")

    Xs, ys = zip(*(make_windows(cells[c]) for c in train_ids))
    X_train, y_train = np.vstack(Xs), np.concatenate(ys)
    d_train = y_train - X_train[:, -1]          # target: capacity change

    test_cap = cells[test_id]
    X_test, y_test = make_windows(test_cap)

    nominal = nominal_capacity(test_cap)
    soh_pct = test_cap / nominal * 100.0        # SoH of the DATASET test cell, not the live battery
    eol_true = find_eol_cycle(test_cap, nominal)
    thr = EOL_SOH * nominal

    print(f"Test cell {test_id} ({'NASA' if is_real else 'Synthetic'}), nominal={nominal:.4f} Ah")
    print(f"  Actual EOL cycle (1-based): {eol_true}")
    print(f"  Initial SoH: {soh_pct[0]:.2f}%")
    print(f"  Final recorded SoH: {soh_pct[-1]:.2f}%")
    if eol_true is not None:
        print(f"  SoH at EOL cycle: {soh_pct[eol_true - 1]:.2f}%")
    else:
        print("  Cell never reached EOL; RUL evaluation skipped.")

    models = build_models()
    one_step = {}
    for name, m in models.items():
        m.fit(X_train, d_train)
        pred = X_test[:, -1] + m.predict(X_test)
        one_step[name] = pred
        print(f"  {name:17s} one-step RMSE: {rmse(pred, y_test):.5f} Ah "
              f"(uses TRUE past capacities; optimistic)")

    # recursive-forecast RUL at several cutoffs
    starts = {}
    skipped = []
    if eol_true is not None:
        print("\n  Recursive RUL forecast (predicted vs true RUL, cycles):")
        print(f"  {'cutoff':>7} {'true':>5} | " +
              " | ".join(f"{n:>22}" for n in models))
        for frac in (0.4, 0.5, 0.6, 0.7, 0.8):
            s = int(round(frac * eol_true))     # cycles observed so far
            if s < W:                           # not enough history for one window
                skipped.append(frac)
                continue
            row = []
            for name, m in models.items():
                fc = rollout(m, test_cap[s - W:s], max_steps=400, stop_cap=thr)
                hit = np.where(fc <= thr)[0]
                if len(hit):
                    eol_pred = s + int(hit[0]) + 1   # forecast[0] is cycle s+1
                    pr = eol_pred - s
                    row.append(f"pred {pr:4d} (err {pr - true_rul(eol_true, s):+4d})")
                else:
                    row.append("no EOL within horizon")
                starts[(frac, name)] = (s, fc)
            print(f"  {s:7d} {true_rul(eol_true, s):5d} | " + " | ".join(f"{r:>22}" for r in row))

    if skipped:
        print(f"  Skipped cutoffs {skipped}: fewer than W={W} observed cycles.")
    if eol_true is not None and not starts:
        print("  No valid forecast cutoff (EOL too early for the window length); rollout panel skipped.")

    # forecast cutoff to draw: the one closest to 50% among those actually evaluated
    plot_frac = None
    if starts:
        plot_frac = min({f for f, _ in starts}, key=lambda f: abs(f - 0.5))

    # ----- plots
    cycles = np.arange(W + 1, len(test_cap) + 1)
    fig, ax = plt.subplots(1, 2, figsize=(14, 5))
    ax[0].plot(cycles, y_test, "k", lw=2, label="Actual")
    colors = {"LinearRegression": "tab:red", "MLP": "tab:blue"}
    for n, p in one_step.items():
        ax[0].plot(cycles, p, "--", color=colors[n], label=f"{n} (RMSE={rmse(p, y_test):.4f})")
    ax[0].axhline(thr, color="gray", ls=":", label="80% SoH")
    ax[0].set_title("One-step-ahead (true history as input)")

    ax[1].plot(np.arange(1, len(test_cap) + 1), test_cap, "k", lw=2, label="Actual")
    ax[1].axhline(thr, color="gray", ls=":", label="80% SoH")
    if plot_frac is not None:
        for n in models:
            s_n, fc = starts[(plot_frac, n)]
            ax[1].plot(np.arange(s_n + 1, s_n + 1 + len(fc)), fc, color=colors[n], label=f"{n} rollout")
        # all models share a cutoff; read it explicitly rather than from a leaked loop variable
        cutoff_cycle = starts[(plot_frac, next(iter(models)))][0]
        ax[1].axvline(cutoff_cycle, color="green", ls="-.", label="Forecast start")
        ax[1].set_title(f"Recursive forecast from {plot_frac:.0%} of EOL")
    else:
        ax[1].set_title("Recursive forecast skipped (no valid cutoff)")

    for a in ax:
        a.set_xlabel("Cycle"); a.set_ylabel("Capacity (Ah)"); a.grid(True); a.legend()
    plt.tight_layout()
    out = res_dir / "soh_rul_comparison.png"
    plt.savefig(out, dpi=150)
    plt.close()
    print(f"\nSaved plot to: {out}")


if __name__ == "__main__":
    main()