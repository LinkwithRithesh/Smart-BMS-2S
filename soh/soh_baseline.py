import warnings
import numpy as np
from sklearn.linear_model import LinearRegression


def make_windows(cap: np.ndarray, w: int = 10):
    """Sliding windows of length w -> next-cycle capacity. Empty arrays if cap is too short."""
    if len(cap) <= w:
        return np.empty((0, w)), np.empty(0)
    X = np.array([cap[i : i + w] for i in range(len(cap) - w)])
    return X, cap[w:]


def evaluate_baseline(cap: np.ndarray, w: int = 10):
    """Train on first 70% of windows and evaluate RMSE on the remaining 30%.

    Note: this is a one-step-ahead score (each test input uses TRUE past capacities),
    so it is optimistic compared with forecasting many cycles ahead.
    """
    cap = np.asarray(cap, dtype=float)
    if cap.ndim != 1:
        raise ValueError("cap must be a 1-D array of per-cycle capacities.")
    if not np.isfinite(cap).all():
        raise ValueError("cap contains NaN or infinite values.")
    if not isinstance(w, (int, np.integer)) or w < 1:
        raise ValueError("w must be a positive integer.")
    if len(cap) <= w + 1:
        raise ValueError("Not enough capacity cycles for baseline training and testing.")

    X, y = make_windows(cap, w=w)
    split = int(0.7 * len(X))
    if split < 1 or len(X) - split < 1:
        raise ValueError(f"Cannot split {len(X)} windows into non-empty train and test sets.")
    if split < w + 1:
        warnings.warn(f"Only {split} training windows for {w} input features; "
                      "the fit is under-determined and the RMSE is unreliable.")

    model = LinearRegression().fit(X[:split], y[:split])
    preds = model.predict(X[split:])
    rmse = float(np.sqrt(np.mean((preds - y[split:]) ** 2)))
    print(f"Baseline LinearRegression RMSE (Ah): {rmse:.5f} "
          f"(train windows: {split}, test windows: {len(X) - split})")
    return model, rmse


if __name__ == "__main__":
    # Example synthetic degradation curve (replace with NASA B0005/B0006/B0007/B0018 or Oxford data)
    rng = np.random.default_rng(0)  # seeded so results are reproducible
    cycles = np.arange(168)
    cap_demo = 2.0 - 0.0025 * cycles + rng.normal(0, 0.005, size=len(cycles))
    evaluate_baseline(cap_demo)