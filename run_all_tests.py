import subprocess
import sys

TESTS = [
    ("Fault simulator", ["fault_simulator.py"]),
    ("Battery simulation and relay checks", ["simulate_bms.py"]),
]

for name, command in TESTS:
    print(f"\n{'=' * 60}")
    print(f"RUNNING: {name}")
    print("=" * 60)

    result = subprocess.run(
        [sys.executable, *command],
        check=False
    )

    if result.returncode != 0:
        print(f"\nFAIL: {name}")
        sys.exit(result.returncode)

    print(f"\nPASS: {name}")

print("\nALL SOFTWARE TESTS PASSED")