"""Build the public test firmware and verify it using the installed Renode."""
import argparse
import json
from math import isclose
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def run(arguments, expected_status=0):
    result = subprocess.run([sys.executable, *map(str, arguments)], cwd=ROOT)
    if result.returncode != expected_status:
        raise RuntimeError(f"Expected exit {expected_status}, got {result.returncode}.")


def run_demo(cc):
    build = ["examples/firmware/build.py"]
    if cc:
        build.extend(("--cc", str(cc)))
    run(build)

    output = Path(mkdtemp(prefix="demo-report-", dir=ROOT / "build"))
    a, b = ROOT / "build/demo-a.elf", ROOT / "build/demo-b.elf"
    config = ["--firmware-config", EXAMPLES / "firmware.json",
              "--board-config", EXAMPLES / "board.json"]

    def observe(name, command, arguments, expected_status):
        destination = output / (name + ".json")
        run(["-m", "robot_firmware_replay", command, *config, *arguments,
             "--report", destination], expected_status)
        return json.loads(destination.read_text(encoding="utf-8"))

    bench = observe("bench", "bench", [
        "--image", a, "--uart-hex", "55", "--expect-hex", "A1",
        "--ir", "0=1024", "--encoder-left", "8", "--sonar", "front=20",
    ], 0)
    if (bench["uart"]["expected_reply"] != "matched" or
            not isclose(bench["samples"][-1]["motors"]["left"]["duty"], 0.25)):
        raise RuntimeError("Bench did not observe the expected A reply and duty.")

    sensor_args = ["--trace", EXAMPLES / "sensor-trace.json", "--baseline", a]
    same = observe("same-image", "compare-sensors", [*sensor_args, "--candidate", a], 0)
    if (same["first_difference"] is not None or
            same["sensor_trace"]["peripheral_check"] != "matched" or
            not all(same["sampled_outputs"][side]["uart"] and
                    same["sampled_outputs"][side]["left_pwm"] for side in ("a", "b"))):
        raise RuntimeError("The A/A run did not observe equal UART and PWM output.")

    different = observe("different-images", "compare-sensors", [
        *sensor_args, "--candidate", b,
    ], 2)
    csv_report = observe("uart-csv", "compare", [
        "--trace", EXAMPLES / "uart.csv", "--baseline", a, "--candidate", b,
    ], 2)
    for report in (different, csv_report):
        point = report["first_replay_difference"]
        pwm = report["first_replay_by_signal"]["left_pwm"]
        if (not point or point["sample_end_ms"] != 96 or
                not {"uart", "left_pwm"}.issubset(point["signals"]) or
                point["last_uart_input"]["injection_ms"] != 64 or
                not isclose(pwm["a"]["duty"], 0.25) or not isclose(pwm["b"]["duty"], 0.75)):
            raise RuntimeError("The A/B run did not observe the expected 96 ms UART and PWM change.")
    print(f"Demo passed: A/A matched, A/B first differed at 96 ms. Reports: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", type=Path, help="path to arm-none-eabi-gcc")
    args = parser.parse_args()
    try:
        run_demo(args.cc)
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        print(f"Demo failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
