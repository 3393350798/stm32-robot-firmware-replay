# STM32 小车固件回放台

[English](README.en.md)

在电脑上用 Renode 运行 **STM32F103C8T6** 固件。给两版固件重放同一段红外、编码器、超声波和串口输入，找到 PWM、方向或 UART 回包首次不同的周期。也可以单独给一版固件设置已知输入，确认虚拟外设是否有响应。

## 跑通示例

首版以 Windows 和 [Renode 1.17.0](https://github.com/renode/renode/releases/tag/v1.17.0) 为验证环境。需要 Python 3.10 或更新版本，命令行工具只用 Python 标准库。构建示例固件需要 [Arm GNU Toolchain](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads) 的 `arm-none-eabi-gcc`，使用自己的已编译固件时可跳过编译工具链。整个示例无需 Webots 或实体板卡。

准备好 Renode，将 `Renode.exe` 所在目录加入 PATH，或在 PowerShell 里设置实际的可执行文件路径。然后在仓库根目录运行下面两行。

```powershell
$env:RENODE = 'D:\tools\renode\Renode.exe'
python examples/run_demo.py
```

如果编译器未加入 PATH，可给 `run_demo.py` 加 `--cc "D:\tools\arm-gcc\bin\arm-none-eabi-gcc.exe"`。脚本构建两份简单的演示固件，运行单固件台架、同版对照、异版对照和 UART CSV 回放，并把 JSON 报告保存在提示的 `build/` 子目录。

[演示固件](examples/firmware/) 收到 USART1 字节 `55`（十六进制）后，A 版回 `A1` 并将 PA0 的 TIM2_CH1 PWM 设为 25%，B 版回 `B2` 并将 PWM 设为 75%。同一份固件 A/A 的期望是无差异，A/B 实测在 96 ms 的采样处首次出现差异，对应 64 ms 注入输入后的首个采样周期。[多传感器示例](examples/sensor-trace.json) 展示如何同时提供各路输入，演示固件只用 UART 驱动这两种可检查的输出。

## 用自己的数据

复制并按需编辑 [板卡配置](examples/board.json) 和 [固件配置](examples/firmware.json)。板卡配置里写明待测外设与虚拟 MCU 引脚的绑定，固件配置里设置 USART、编码器每转计数、红外阈值、电机方向和 CPU 指令率。CLI 传入的相对路径基于当前目录，固件配置中的相对 `image` 和 `renode` 路径基于配置文件所在目录。支持 ELF、ELF 格式的 AXF、Intel HEX 和 BIN，BIN 需要核对加载地址。

以下命令可直接复用示例镜像。若只想构建它们，运行 `python examples/firmware/build.py`，也可加 `--cc`。

```powershell
python -m robot_firmware_replay bench --firmware-config examples/firmware.json --board-config examples/board.json --image build/demo-a.elf --ir 0=1024 --encoder-left 64 --sonar front=20 --uart-hex 55 --expect-hex A1

python -m robot_firmware_replay compare --firmware-config examples/firmware.json --board-config examples/board.json --trace examples/uart.csv --baseline build/demo-a.elf --candidate build/demo-b.elf

python -m robot_firmware_replay compare-sensors --firmware-config examples/firmware.json --board-config examples/board.json --trace examples/sensor-trace.json --baseline build/demo-a.elf --candidate build/demo-b.elf --report build/ab.json
```

| 命令 | 输入及结果 |
| --- | --- |
| `bench` | 施加 12 位红外值、带符号的编码器四倍频计数、厘米距离或无回波，以及串口字节。观察 PWM 占空比、方向、超声波触发与回波次数及预期 UART 字节是否出现。 |
| `compare` | 读取 [UART CSV 示例](examples/uart.csv) 格式。必需列为 `time_ms,hex`，同一时刻的多条记录保留原顺序，空字段表示不发送。字节在当时或下一个虚拟周期边界入队。 |
| `compare-sensors` | 按原采集周期重放最长 5 秒的短片。周期可为 4、8、16 或 32 ms，样本按该周期从 0 ms 连续排列。每条样本包含归一化红外 `ir`、米制距离 `sonar_m`（0 表示无回波）、左右轮角度 `encoder_rad`（弧度）和字节数组 `uart_in`。支持月光杯固件输入片段的 v1 与 v2。v2 会在运行前核对录制时的外设配置，v1 会标记配置未核对。 |

可加 `--report FILE` 写入 JSON，选择一个尚不存在的文件名。比较报告中的 `first_difference` 包含预热，`first_replay_difference` 从输入回放开始计算，`first_replay_by_signal` 给出各信号的时间及差异。PWM 为 `null` 表示未能取得该值。退出码 `0` 表示台架完成（若要求回包则已匹配）或比较未观察到差异，`2` 表示期望回包未出现或比较有差异，`1` 表示配置或运行错误。命令行参数错误也返回 `2`。各子命令的 `--help` 列出了时间和输入选项。

每次都从固件复位开始。回放不会恢复原来录制时的 MCU 内存和外设状态，固件的 PWM 也不会改变已经录制好的输入。比较结果只覆盖虚拟模型按周期观察到的行为，实体供电、接线和实际时序仍需在硬件上验证。原始 CSV、输入片段和镜像可能含私有协议或代码。报告不附 UART 原文或镜像，分享前仍应检查其中的采样值及可选标记。

本项目从 [月光杯仿真练习台 v0.16.0](https://github.com/3393350798/yueguang-cup-simulator/tree/v0.16.0) 提取，按 [MIT](LICENSE) 发布，沿用 [Renode 模型及扩展的第三方许可](robot_firmware_replay/firmware/RENODE-LICENSE.txt)。[第三方说明](THIRD_PARTY.md)
