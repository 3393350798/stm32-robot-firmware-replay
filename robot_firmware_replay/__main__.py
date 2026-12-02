"""Command line interface for the STM32 peripheral bench and replay."""

import argparse
import csv
from pathlib import Path
import sys

from . import bench, replay
from .report import check_report_destination


def main(argv=None):
    parser = argparse.ArgumentParser(description='STM32F103C8T6 外设测试和两版固件回放对照')
    commands = parser.add_subparsers(dest='command', required=True)
    bench_parser = commands.add_parser('bench', help='给一份固件施加已知外设输入')
    uart_parser = commands.add_parser('compare', help='按同一份串口 CSV 对照两份固件')
    sensors_parser = commands.add_parser('compare-sensors', help='按同一份传感器和串口 JSON 对照两份固件')
    for command in (bench_parser, uart_parser, sensors_parser):
        command.add_argument('--firmware-config', type=Path, required=True, help='固件配置 JSON')
        command.add_argument('--board-config', type=Path, required=True, help='引脚绑定 JSON')
        command.add_argument('--report', type=Path, help='写入新 JSON 报告，不能覆盖已有文件')
        command.add_argument('--warmup-ms', type=int, default=128, help='预热虚拟时长，默认 128 ms')
    bench_parser.add_argument('--image', type=Path, help='固件镜像，可覆盖固件配置中的 image')
    bench_parser.add_argument('--step-ms', type=int, choices=(4, 8, 16, 32), default=32)
    bench_parser.add_argument('--duration-ms', type=int, default=320, help='测试虚拟时长，默认 320 ms')
    bench_parser.add_argument('--inputs-after-warmup', action='store_true',
                              help='预热期间红外为 0、超声波无回波，测试开始才施加输入')
    bench_parser.add_argument('--ir', default='', help='12 位红外输入，例如 0=1024,1=3072')
    bench_parser.add_argument('--encoder-left', type=int, default=0, help='左轮四倍频后计数增量')
    bench_parser.add_argument('--encoder-right', type=int, default=0, help='右轮四倍频后计数增量')
    bench_parser.add_argument('--sonar', default='', help='距离（cm），例如 front=20,left=none')
    bench_parser.add_argument('--uart-hex', default='', help='十六进制测试帧，不同周期的帧可用英文分号分隔')
    bench_parser.add_argument('--expect-hex', default='', help='测试阶段 MCU 输出中应出现的十六进制字节序列')
    bench_parser.add_argument('--show-uart', action='store_true', help='仅在终端显示最多 512 字节测试 TX')
    for command in (uart_parser, sensors_parser):
        command.add_argument('--trace', type=Path, required=True, help='输入记录')
        command.add_argument('--baseline', type=Path, required=True, help='基线 A 固件镜像')
        command.add_argument('--candidate', type=Path, required=True, help='候选 B 固件镜像')
        command.add_argument('--tail-ms', type=int, default=256, help='末段观察虚拟时长，默认 256 ms')
        command.add_argument('--timeout-s', type=int, default=180, help='每版运行的电脑等待上限，默认 180 秒')
    uart_parser.add_argument('--source', choices=('recorded', 'openmv', 'computer'), default='recorded',
                             help='报告中的串口记录来源标记')
    uart_parser.add_argument('--step-ms', type=int, choices=(8, 16, 32), default=32)
    args = parser.parse_args(argv)
    try:
        check_report_destination(args.report)
        return bench.run(args) if args.command == 'bench' else replay.run(args)
    except KeyboardInterrupt:
        print('已取消运行。', file=sys.stderr)
        return 130
    except (ValueError, KeyError, OSError, RuntimeError, csv.Error) as error:
        print(f'运行未完成：{error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
