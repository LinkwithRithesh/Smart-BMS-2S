import math
import sys

# ---------------------------------------------------------------- flags
OV = 1 << 0
UV = 1 << 1
OC = 1 << 2
OT = 1 << 3
UT = 1 << 4
BAL = 1 << 5
SENSOR = 1 << 6

PROTECTION_BITS = (OV, UV, OC, OT, UT, SENSOR)

# Structural sensor faults: immediate latch
SF_ADS = 1 << 0
SF_INA = 1 << 1
SF_CAL = 1 << 2

# ---------------------------------------------------------------- limits
OV_LIMIT = 4.25
UV_LIMIT = 3.00
OC_LIMIT = 2.00
OT_LIMIT = 55.0
UT_LIMIT = 0.0

FAULT_DEBOUNCE_SAMPLES = 3
V_HYST = 0.05
BAL_DIFF_V = 0.030
BAL_MIN_V = 3.90

def _ok(x, lo, hi):
    """True if x is a finite number within [lo, hi]."""
    return isinstance(x, (int, float)) and math.isfinite(x) and lo <= x <= hi


class ProtectionModel:
    def __init__(self):
        self.fault_latched = False
        self.fault_flags = 0
        self.structural_flags = 0
        self.bad_sample_count = 0
        self.pending_fault_flags = 0
        self.armed = False
    # ------------------------------------------------------------------
    def check_sample(self, v1, v2, current, temp1, temp2,
                     ads_ok=True, ina_ok=True, calibration_ok=True):

        sensor_mask = 0
        flags = 0

        # Structural sensor faults
        if not ads_ok:
            sensor_mask |= SF_ADS
        if not ina_ok:
            sensor_mask |= SF_INA
        if not calibration_ok:
            sensor_mask |= SF_CAL

        # Validate readings
        valid_v1 = _ok(v1, 0.5, 5.5)
        valid_v2 = _ok(v2, 0.5, 5.5)
        valid_i = _ok(current, -10.0, 10.0)
        valid_t1 = _ok(temp1, -40.0, 125.0) and -40.0 < temp1 < 125.0
        valid_t2 = _ok(temp2, -40.0, 125.0) and -40.0 < temp2 < 125.0

        if not all([valid_v1, valid_v2, valid_i, valid_t1, valid_t2]):
            flags |= SENSOR

        # Check each valid cell independently
        volts = [
            v for v, ok in ((v1, valid_v1), (v2, valid_v2)) if ok
        ]

        if any(v > OV_LIMIT for v in volts):
            flags |= OV
        if any(v < UV_LIMIT for v in volts):
            flags |= UV

        # Current protection
        if valid_i and abs(current) > OC_LIMIT:
            flags |= OC

        # Temperature protection
        temps = [
            t for t, ok in ((temp1, valid_t1), (temp2, valid_t2)) if ok
        ]

        if any(t > OT_LIMIT for t in temps):
            flags |= OT
        if any(t < UT_LIMIT for t in temps):
            flags |= UT

        if sensor_mask:
            flags |= SENSOR

        # Arm after first fully valid sample
        if flags == 0:
            self.armed = True

        # Shared consecutive-sample debounce
        if flags != 0:
            self.bad_sample_count += 1
            self.pending_fault_flags |= flags
        else:
            self.bad_sample_count = 0
            self.pending_fault_flags = 0

        # Structural faults latch immediately
        if sensor_mask or self.bad_sample_count >= FAULT_DEBOUNCE_SAMPLES:
            self.fault_latched = True
            self.fault_flags |= self.pending_fault_flags

        relay_closed = self.armed and not self.fault_latched

        return flags, relay_closed

    # ------------------------------------------------------------------
    def reset(self, v1, v2, current, temp1, temp2,
              ads_ok=True, ina_ok=True, calibration_ok=True):

        safe = (
            ads_ok and ina_ok and calibration_ok
            and _ok(v1, UV_LIMIT + V_HYST, OV_LIMIT - V_HYST)
            and _ok(v2, UV_LIMIT + V_HYST, OV_LIMIT - V_HYST)
            and _ok(current, -0.9 * OC_LIMIT, 0.9 * OC_LIMIT)
            and _ok(temp1, UT_LIMIT + 2, OT_LIMIT - 2)
            and _ok(temp2, UT_LIMIT + 2, OT_LIMIT - 2)
        )

        if self.fault_latched and safe:
            self.fault_latched = False
            self.fault_flags = 0
            self.structural_flags = 0
            self.bad_sample_count = 0
            self.pending_fault_flags = 0

            return True

        return False
    def update_balancing(self, v1, v2, current):
        bal1 = False
        bal2 = False

        data_ok = (
            _ok(v1, 0.5, 5.5)
            and _ok(v2, 0.5, 5.5)
            and _ok(current, -10.0, 10.0)
        )

        if not self.fault_latched and data_ok and current < -0.05:
            vmin = min(v1, v2)

            if (v1 - vmin) > BAL_DIFF_V and v1 > BAL_MIN_V:
                bal1 = True

            if (v2 - vmin) > BAL_DIFF_V and v2 > BAL_MIN_V:
                bal2 = True

        if bal1 or bal2:
            self.fault_flags |= BAL
        else:
            self.fault_flags &= ~BAL

        return bal1, bal2
# ---------------------------------------------------------------- tests
def normal_sample(**changes):
    s = {"v1": 3.80, "v2": 3.82, "current": 0.50, "temp1": 30.0, "temp2": 31.0}
    s.update(changes)
    return s


def report(name, passed, extra=""):
    print(f"{'PASS' if passed else 'FAIL'}: {name}{extra}")
    return bool(passed)


def run_test(name, samples, expected_flag, immediate=False):
    model = ProtectionModel()
    for s in samples:
        model.check_sample(**s)

    passed = model.fault_latched and bool(model.fault_flags & expected_flag)
    if immediate:
        passed = passed and model.bad_sample_count == 1
    return report(name, passed,
                  f" | Latched={model.fault_latched} | Flags={model.fault_flags}")


def main():
    print("\nSMART BMS 2S - SOFTWARE FAULT SIMULATOR")
    print("=" * 48)
    results = []
        # Passive balancing tests

    m = ProtectionModel()
    b1, b2 = m.update_balancing(4.00, 3.95, -0.50)
    results.append(report(
        "Balancing higher cell during charging",
        b1 and not b2 and bool(m.fault_flags & BAL)
    ))

    m = ProtectionModel()
    b1, b2 = m.update_balancing(3.95, 4.00, -0.50)
    results.append(report(
        "Balancing second cell when it is higher",
        not b1 and b2
    ))

    m = ProtectionModel()
    b1, b2 = m.update_balancing(4.00, 3.98, -0.50)
    results.append(report(
        "Balancing disabled below voltage difference",
        not b1 and not b2
    ))

    m = ProtectionModel()
    b1, b2 = m.update_balancing(4.00, 3.95, 0.50)
    results.append(report(
        "Balancing disabled during discharge",
        not b1 and not b2
    ))

    m = ProtectionModel()
    b1, b2 = m.update_balancing(4.00, 3.95, -0.50)
    m.fault_latched = True
    b1, b2 = m.update_balancing(4.00, 3.95, -0.50)
    results.append(report(
        "Balancing disabled after fault latch",
        not b1 and not b2
    ))


    # Normal operation
    m = ProtectionModel()
    flags, relay = m.check_sample(**normal_sample())
    results.append(report("Normal operation",
                          flags == 0 and relay and not m.fault_latched))

    # Relay stays open until the first clean sample
    m = ProtectionModel()
    _, relay = m.check_sample(**normal_sample(v1=4.30))
    results.append(report("Relay open before arming", not relay))

    # Three-sample protection tests
    tests = [
        ("Overvoltage", {"v1": 4.30}, OV),
        ("Undervoltage", {"v2": 2.90}, UV),
        ("Overcurrent", {"current": 2.50}, OC),
        ("Overcurrent (charge direction)", {"current": -2.50}, OC),
        ("Overtemperature", {"temp1": 60.0}, OT),
        ("Undertemperature", {"temp2": -5.0}, UT),
        ("Invalid temperature sensor", {"temp1": -99.0}, SENSOR),
        ("NaN voltage reading", {"v1": float("nan")}, SENSOR),
    ]
    for name, changes, expected in tests:
        samples = [normal_sample(**changes) for _ in range(3)]
        results.append(run_test(name, samples, expected))

    # Fault on one cell is not hidden by an invalid reading on the other
    samples = [normal_sample(v1=float("nan"), v2=4.30) for _ in range(3)]
    results.append(run_test("OV still caught with other cell invalid",
                            samples, OV))

    # Structural faults: immediate latch
    for name, kw in [("ADS", {"ads_ok": False}),
                     ("INA", {"ina_ok": False}),
                     ("Calibration", {"calibration_ok": False})]:
        results.append(run_test(f"{name} structural failure",
                                [normal_sample(**kw)], SENSOR, immediate=True))

    # Debounce
    m = ProtectionModel()
    for _ in range(2):
        m.check_sample(**normal_sample(v1=4.30))
    results.append(report("Two-sample debounce", not m.fault_latched))

    m.check_sample(**normal_sample(v1=4.30))
    results.append(report("Third-sample latching",
                          m.fault_latched and bool(m.fault_flags & OV)))

    # A clean sample in the middle restarts the count
    m = ProtectionModel()
    for s in [normal_sample(v1=4.30), normal_sample(v1=4.30),
              normal_sample(), normal_sample(v1=4.30)]:
        m.check_sample(**s)
    results.append(report("Glitch recovery resets debounce",
                          not m.fault_latched))

    # Different faults across three consecutive bad samples
    m = ProtectionModel()
    for s in [normal_sample(v1=4.30),
              normal_sample(current=2.50),
              normal_sample(temp1=60.0)]:
        m.check_sample(**s)

    results.append(report(
        "Mixed faults latch after 3 bad samples",
        m.fault_latched
        and (m.fault_flags & (OV | OC | OT)) == (OV | OC | OT)
    ))

    # Reset behaviour
    def latched_model():
        mm = ProtectionModel()
        for _ in range(3):
            mm.check_sample(**normal_sample(v1=4.30))
        return mm

    mm = latched_model()
    ok = mm.reset(v1=3.80, v2=3.82, current=0.0, temp1=30.0, temp2=31.0)
    results.append(report("Safe reset", ok and not mm.fault_latched
                          and mm.fault_flags == 0))

    mm = latched_model()
    ok = mm.reset(v1=4.22, v2=3.82, current=0.0, temp1=30.0, temp2=31.0)
    results.append(report("Reset refused (voltage inside hysteresis)",
                          not ok and mm.fault_latched))

    mm = latched_model()
    ok = mm.reset(v1=3.80, v2=3.82, current=0.0, temp1=float("nan"),
                  temp2=31.0)
    results.append(report("Reset refused (NaN reading)",
                          not ok and mm.fault_latched))

    mm = latched_model()
    ok = mm.reset(v1=3.80, v2=3.82, current=0.0, temp1=30.0, temp2=31.0,
                  ads_ok=False)
    results.append(report("Reset refused (sensor unhealthy)",
                          not ok and mm.fault_latched))

    print("=" * 48)
    passed = sum(results)
    print(f"RESULT: {passed}/{len(results)} tests passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())