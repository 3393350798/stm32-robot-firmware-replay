# STM32 Robot Firmware Replay

[简体中文](README.md)

Run **STM32F103C8T6** firmware on your computer with Renode. Replay the same infrared, encoder, ultrasonic and UART inputs against two builds, then find the first cycle where PWM, direction or UART output differs. For a single build, use the bench to apply known inputs and inspect the virtual peripherals.

## Run the demo

The initial release targets Windows and [Renode 1.17.0](https://github.com/renode/renode/releases/tag/v1.17.0). The CLI runs on Python 3.10 or newer and uses the standard library. Building the demo requires `arm-none-eabi-gcc` from the [Arm GNU Toolchain](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads). You can skip the toolchain if you already have compiled firmware. The demo runs without Webots or a physical board.

Add the directory containing `Renode.exe` to PATH, or set the path to the executable in PowerShell. Then run these commands from the repository root.

```powershell
$env:RENODE = 'D:\tools\renode\Renode.exe'
python examples/run_demo.py
```

If the compiler is missing from PATH, pass `--cc "D:\tools\arm-gcc\bin\arm-none-eabi-gcc.exe"` to `run_demo.py`. The script builds two small firmware images, runs the single-build bench, same-build comparison, different-build comparison and UART CSV replay, then prints the directory under `build/` containing the JSON reports.

On receiving the byte `55` (hex) over USART1, [demo firmware](examples/firmware/) A sends `A1` and sets TIM2_CH1 PWM on PA0 to 25%. Build B sends `B2` and sets PWM to 75%. A/A is expected to show no differences, and A/B should identify the first differing sample after the input. The [sensor fixture](examples/sensor-trace.json) shows how to provide several input types together. The demo firmware uses UART to trigger the reply and PWM change. In the verified demo, UART input is injected at 64 ms and A/B first differs at the 96 ms sample.

## Run your own firmware

Copy and edit the [board configuration](examples/board.json) and [firmware configuration](examples/firmware.json). The board file maps peripheral signals to virtual MCU pins. The firmware file configures the USART, encoder counts per revolution, IR threshold, motor directions and CPU instruction rate. Relative command-line paths use the current directory. Relative `image` and `renode` values in the firmware configuration use that file's directory. The loader supports ELF, ELF-format AXF, Intel HEX and BIN. Check the load address for BIN files.

The commands below use the demo images. To build them without running the demo, run `python examples/firmware/build.py`. It also accepts `--cc`.

```powershell
python -m robot_firmware_replay bench --firmware-config examples/firmware.json --board-config examples/board.json --image build/demo-a.elf --ir 0=1024 --encoder-left 64 --sonar front=20 --uart-hex 55 --expect-hex A1

python -m robot_firmware_replay compare --firmware-config examples/firmware.json --board-config examples/board.json --trace examples/uart.csv --baseline build/demo-a.elf --candidate build/demo-b.elf

python -m robot_firmware_replay compare-sensors --firmware-config examples/firmware.json --board-config examples/board.json --trace examples/sensor-trace.json --baseline build/demo-a.elf --candidate build/demo-b.elf --report build/ab.json
```

| Command | Inputs and observations |
| --- | --- |
| `bench` | Applies 12-bit infrared values, signed quadrature encoder counts, ultrasonic distances in centimetres or no echo, and UART bytes. Reports PWM, direction, trigger and echo counts, and whether the expected reply appeared. |
| `compare` | Reads a [UART CSV](examples/uart.csv) with required columns `time_ms,hex`. Rows with the same time keep their order. An empty hex field sends no bytes. Bytes are queued on the specified or next virtual cycle boundary. |
| `compare-sensors` | Replays up to five seconds at a recorded period of 4, 8, 16 or 32 ms. Samples start at 0 ms and follow that period without gaps. Each sample provides normalized infrared values `ir`, ultrasonic distances in metres `sonar_m` (0 for no echo), left and right wheel angles in radians `encoder_rad`, and a UART byte array `uart_in`. Supports v1 and v2 Moonlight Cup firmware input traces. V2 checks the recorded peripheral settings before replay. V1 records the settings as unchecked. |

Use `--report FILE` to write JSON to a new file. `first_difference` includes warmup, `first_replay_difference` starts at replay time zero, and `first_replay_by_signal` provides the timing and difference for each signal. A `null` PWM reading means the value was unavailable. Exit code `0` means the bench finished with any required reply found, or the comparison found no differences. `2` means a missing expected reply or a difference in the comparison. `1` means a configuration or execution error. Invalid command-line arguments also return `2`. Use a subcommand's `--help` for timing and input options.

Each run starts at firmware reset. Replay uses the recorded inputs as supplied, so PWM changes do not feed back into the sensor trace. A trace that starts during a run cannot restore the original MCU state. Validate wiring, power and timing on hardware. Raw traces and firmware images may contain private protocols or code. Reports omit raw UART bytes and firmware images, but may include sensor readings and optional trace markers. Review them before sharing.

Extracted from [Moonlight Cup Simulator v0.16.0](https://github.com/3393350798/yueguang-cup-simulator/tree/v0.16.0). Licensed under [MIT](LICENSE), with [third-party Renode notices](robot_firmware_replay/firmware/RENODE-LICENSE.txt). [Third-party details](THIRD_PARTY.md)
