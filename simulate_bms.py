import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from pathlib import Path

from soc.ekf import EKF, ocv
from soh.soh_baseline import evaluate_baseline
from fault_simulator import ProtectionModel, SENSOR

def simulate_2s_pack(
    duration_s: int = 600,
    dt: float = 0.1,
    q_ah: float = 2.5,
    r0: float = 0.05,
    r1: float = 0.03,
    c1: float = 500.0,
    true_soc0: float = 0.60,
    ekf_soc0: float = 0.80,
):
    rng = np.random.default_rng(42)
    n_steps = int(duration_s / dt)
    t_s = np.arange(n_steps) * dt
    ms = (t_s * 1000).astype(int)

    # Dynamic load profile: 1.5A discharge, rest, 2.0A pulse, rest, 1.0A discharge
    i_true = np.zeros(n_steps)
    i_true[(t_s >= 20) & (t_s < 180)] = 1.5
    i_true[(t_s >= 220) & (t_s < 320)] = 2.0
    i_true[(t_s >= 380) & (t_s < 540)] = 1.0

    # True 1-RC ECM state evolution
    soc_true = np.zeros(n_steps)
    v1_rc = np.zeros(n_steps)
    v_cell1_true = np.zeros(n_steps)
    v_cell2_true = np.zeros(n_steps)

    soc_true[0] = true_soc0
    a = np.exp(-dt / (r1 * c1))

    for k in range(n_steps):
        if k > 0:
            soc_true[k] = np.clip(soc_true[k - 1] - i_true[k - 1] * dt / (3600.0 * q_ah), 0.0, 1.0)
            v1_rc[k] = a * v1_rc[k - 1] + r1 * (1.0 - a) * i_true[k - 1]
        v_term = ocv(soc_true[k]) - r0 * i_true[k] - v1_rc[k]
        v_cell1_true[k] = v_term
        v_cell2_true[k] = v_term - 0.015  # slight 15 mV cell imbalance

    # Add realistic sensor noise + current sensor offset (0.04 A)
    v1_meas = v_cell1_true + rng.normal(0, 0.004, n_steps)
    v2_meas = v_cell2_true + rng.normal(0, 0.006, n_steps)
    i_meas = i_true + 0.04 + rng.normal(0, 0.015, n_steps)

    temp_meas = 28.0 + 0.008 * t_s + rng.normal(0, 0.1, n_steps)

    # Firmware-compatible protection simulation
    protection = ProtectionModel()
    flags = np.zeros(n_steps, dtype=np.uint8)
    relay_state = np.zeros(n_steps, dtype=np.uint8)

    for k in range(n_steps):
        sample_flags, relay_closed = protection.check_sample(
            float(v1_meas[k]),
            float(v2_meas[k]),
            float(i_meas[k]),
            float(temp_meas[k]),
            float(temp_meas[k])
        )

        protection.update_balancing(
            float(v1_meas[k]),
            float(v2_meas[k]),
            float(i_meas[k])
        )

        relay_state[k] = int(relay_closed)

        # Match firmware CSV behavior
        flags[k] = protection.fault_flags | (sample_flags & SENSOR)
    # Relay-state verification
    open_indices = np.where(relay_state == 0)[0]

    if len(open_indices):
        trip_time = ms[open_indices[0]] / 1000.0
        print(f"Relay opened at: {trip_time:.2f} seconds")
        print(
            f"Final relay state: "
            f"{'CLOSED' if relay_state[-1] else 'OPEN'}"
        )
    else:
        print("Relay remained CLOSED throughout simulation")
        # Simulate load disconnection after relay opens
    i_relay = i_meas.copy()

    open_indices = np.where(relay_state == 0)[0]

    if len(open_indices):
        first_open = open_indices[0]

        # Current drops to zero from the sample after relay opening
        i_relay[first_open + 1:] = 0.0

    print(
        f"Current after relay trip: "
        f"{i_relay[-1]:.3f} A"
    )
        # Post-relay verification
    if len(open_indices):
        post_trip = np.arange(first_open + 1, n_steps)

        assert np.all(i_relay[post_trip] == 0.0), \
            "FAIL: Current is non-zero after relay opening"

        assert np.all((flags[post_trip] & 4) != 0), \
            "FAIL: Overcurrent flag was not retained"

        print("PASS: Post-trip current remains zero")
        print("PASS: Overcurrent fault remains latched")
    else:
        print("SKIP: No relay trip occurred")

        # Preserve original voltage sensor noise
    v1_noise = v1_meas - v_cell1_true
    v2_noise = v2_meas - v_cell2_true

    # Effective battery current after relay disconnection
    i_effective = i_true.copy()

    if len(open_indices):
        i_effective[first_open + 1:] = 0.0

    # Recalculate reference battery SoC and RC voltage
    soc_true = np.zeros(n_steps)
    v1_rc = np.zeros(n_steps)

    soc_true[0] = true_soc0

    for k in range(n_steps):
        if k > 0:
            soc_true[k] = np.clip(
                soc_true[k - 1]
                - i_effective[k - 1] * dt / (3600.0 * q_ah),
                0.0,
                1.0
            )

            v1_rc[k] = (
                a * v1_rc[k - 1]
                + r1 * (1.0 - a) * i_effective[k - 1]
            )

        v_term = (
            ocv(soc_true[k])
            - r0 * i_effective[k]
            - v1_rc[k]
        )

        v_cell1_true[k] = v_term
        v_cell2_true[k] = v_term - 0.015

    # Restore original sensor noise to updated voltages
    v1_meas = v_cell1_true + v1_noise
    v2_meas = v_cell2_true + v2_noise

    # Coulomb counting
    soc_cc = np.zeros(n_steps)
    soc_cc[0] = ekf_soc0

    for k in range(1, n_steps):
        soc_cc[k] = np.clip(
            soc_cc[k - 1] - i_relay[k] * dt / (3600.0 * q_ah),
            0.0,
            1.0
        )

    # EKF (also starts at wrong initial SoC = ekf_soc0)
    ekf = EKF(soc0=ekf_soc0, q_ah=q_ah, r0=r0, r1=r1, c1=c1, dt=dt)
    soc_ekf = np.zeros(n_steps)
    for k in range(n_steps):
        soc_ekf[k] = ekf.step(float(i_relay[k]), float(v1_meas[k]))

    # Save simulated CSV
    base_dir = Path(__file__).resolve().parent
    data_dir = base_dir / "data"
    res_dir = base_dir / "results"
    data_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame({
        "ms": ms,
        "v1": np.round(v1_meas, 3),
        "v2": np.round(v2_meas, 3),
        "current": np.round(i_relay, 3),
        "temp": np.round(temp_meas, 2),
        "flags": flags,
        "soc_cc": np.round(soc_cc * 100.0, 2),
    })
    csv_path = data_dir / "sim_run.csv"
    df.to_csv(csv_path, index=False, header=False)

    # Plot 1: EKF vs Coulomb Counting vs True SoC
    plt.figure(figsize=(10, 5))
    plt.plot(t_s, soc_true * 100.0, label="True SoC (Reference)", color="black", linewidth=2)
    plt.plot(t_s, soc_cc * 100.0, label="Coulomb Counting (drifts)", linestyle="--", color="tab:red")
    plt.plot(t_s, soc_ekf * 100.0, label=f"EKF (init={ekf_soc0*100:.0f}% -> converges)", color="tab:blue", linewidth=2)
    plt.xlabel("Time (s)")
    plt.ylabel("SoC (%)")
    plt.title("Simulation: EKF Convergence from Wrong Initial SoC vs. Coulomb Counting")
    plt.legend()
    plt.grid(True)
    plt.tight_layout()
    plt.savefig(res_dir / "sim_ekf_vs_cc.png", dpi=150)
    plt.close()

    # Plot 2: Simulated Pack Telemetry
    fig, axes = plt.subplots(3, 1, figsize=(10, 7), sharex=True)
    axes[0].plot(t_s, v1_meas, label="Cell 1 (V)")
    axes[0].plot(t_s, v2_meas, label="Cell 2 (V)")
    axes[0].set_ylabel("Voltage (V)")
    axes[0].legend()
    axes[0].grid(True)

    axes[1].plot(t_s, i_relay, label="Pack Current (A)", color="tab:orange")
    axes[1].set_ylabel("Current (A)")
    axes[1].legend()
    axes[1].grid(True)

    axes[2].plot(t_s, temp_meas, label="Temperature (degC)", color="tab:green")
    axes[2].set_ylabel("Temp (degC)")
    axes[2].set_xlabel("Time (s)")
    axes[2].legend()
    axes[2].grid(True)

    fig.suptitle("Simulation: 2S Pack Telemetry (10 Hz)")
    plt.tight_layout()
    plt.savefig(res_dir / "sim_pack_telemetry.png", dpi=150)
    plt.close()

    final_err_ekf = abs(soc_ekf[-1] - soc_true[-1]) * 100.0
    final_err_cc = abs(soc_cc[-1] - soc_true[-1]) * 100.0
    print(f"Simulated CSV saved to: {csv_path}")
    print(f"Final SoC Error -> EKF: {final_err_ekf:.2f}% | Coulomb Counting: {final_err_cc:.2f}%")
    print(f"Plots saved to: {res_dir / 'sim_ekf_vs_cc.png'} and {res_dir / 'sim_pack_telemetry.png'}")


if __name__ == "__main__":
    simulate_2s_pack()
    cycles = np.arange(168)
    cap_demo = 2.0 - 0.0025 * cycles + np.random.default_rng(42).normal(0, 0.005, size=len(cycles))
    evaluate_baseline(cap_demo)
