"""在独立 Renode 会话中施加已知输入，观察虚拟 F103 外设。"""
import math
import re
import time

from .firmware.pins import resolve_pin
from .bridge import FirmwareBridge
from .config import load_setup
from .report import write_report


SIDES = ('left', 'right')
SIDE_NAMES = ('左轮', '右轮')
MODE_NAMES = {'not_bound': '未绑定', 'input': '仍为输入', 'output': '普通输出', 'alternate': '复用输出'}
MAX_FRAME = 256
MAX_TX_PREVIEW = 512


def assignments(text, label):
    parsed = {}
    for item in text.replace('，', ',').split(',') if text.strip() else ():
        key, separator, value = item.partition('=')
        key, value = key.strip(), value.strip()
        if not separator or not key or not value or key in parsed:
            raise ValueError(f'{label}请用 名称=数值，以逗号隔开，每项只能设置一次。')
        parsed[key] = value
    return parsed


def number(text, lower, upper, label, cast=int):
    try:
        value = cast(text)
    except (ValueError, TypeError) as error:
        raise ValueError(f'{label}必须是数字。') from error
    if not lower <= value <= upper:
        raise ValueError(f'{label}必须在 {lower} 到 {upper} 之间。')
    return value


def hex_data(text):
    try:
        result = bytes.fromhex(text)
    except ValueError as error:
        raise ValueError('HEX 请输入成对的十六进制数，例如 A1 05，每次最多 256 字节。') from error
    if not 1 <= len(result) <= MAX_FRAME:
        raise ValueError('每帧 HEX 长度须为 1～256 字节。')
    return result


def adc_channel(pin):
    if pin.startswith('PA') and int(pin[2:]) < 8:
        return int(pin[2:])
    return {'PB0': 8, 'PB1': 9}.get(pin)


def build_plan(args, firmware, board):
    step = args.step_ms
    warmup = number(args.warmup_ms, step, 2048, '预热时长（ms）')
    duration = number(args.duration_ms, step, 4096, '测试时长（ms）')
    if warmup % step or duration % step:
        raise ValueError('预热和测试时长必须是步长的整数倍。')
    if (warmup + duration) // step > 512:
        raise ValueError('一次最多记录 512 个周期，请缩短测试或增大步长。')
    bindings = board['bindings']
    adc = [0] * 32
    selected = {}
    for key, raw in assignments(args.ir, '红外').items():
        if not re.fullmatch(r'(?:ir)?(?:0|[1-9][0-9]?)', key):
            raise ValueError('红外通道请写 0 或 ir0 等编号。')
        index = number(key.removeprefix('ir'), 0, 31, '红外通道')
        role = f'ir{index}'
        if role in selected:
            raise ValueError(f'红外通道 {role} 设置了两次。')
        if role not in bindings:
            raise ValueError(f'{role} 未绑定。请在板卡配置中填写 GPIO。')
        pin = resolve_pin(bindings[role], board.get('mcu_reference', ''))
        adc[index] = number(raw, 0, 4095, '红外输入')
        selected[role] = dict(pin=pin, adc_channel=adc_channel(pin), input_12bit=adc[index],
                              gpio_high=adc[index]/4095 >= firmware['ir_threshold'])
    encoders = {}
    for side, label, value in zip(SIDES, SIDE_NAMES, (args.encoder_left, args.encoder_right)):
        edges = number(value, -4096, 4096, '编码器计数')
        if edges and any(f'encoder_{side}_{phase}' not in bindings for phase in ('a', 'b')):
            raise ValueError(f'{label}编码器需要同时绑定 A、B 相。')
        encoders[side] = edges
    sonars = {}
    for name, raw in assignments(args.sonar, '超声波').items():
        if any(f'sonar_{name}_{signal}' not in bindings for signal in ('trig', 'echo')):
            raise ValueError(f'超声波 {name} 需要同时绑定 Trig、Echo。')
        centimeters = None if raw.lower() in ('none', 'off', '无回波') else number(raw, 2, 400, '距离（cm）', float)
        sonars[name] = centimeters
    frames = [hex_data(frame) for frame in args.uart_hex.split(';')] if args.uart_hex.strip() else []
    if len(frames) > min(16, duration // step):
        raise ValueError('UART 最多 16 帧，每个测试周期发一帧；可延长测试时长。')
    expected = hex_data(args.expect_hex) if args.expect_hex.strip() else b''
    if expected and not frames:
        raise ValueError('要检查请求的回包，请先输入自己的测试帧。')
    return dict(step_ms=step, warmup_ms=warmup, duration_ms=duration, inputs_after_warmup=args.inputs_after_warmup,
                adc=adc, selected_ir=selected, encoders=encoders, sonar_cm=sonars, frames=frames, expected=expected)


def run_bench(firmware, board, plan, show_uart=False, progress=print):
    progress('正在启动独立 Renode。')
    bridge = FirmwareBridge(firmware, board)
    clock = time.monotonic()
    snapshots = []
    preview = tail = b''
    matched = False
    startup_tx = test_tx = 0
    step_ms, warmup_ms, duration_ms = (plan[key] for key in ('step_ms', 'warmup_ms', 'duration_ms'))
    expected = plan['expected']
    zero = {side: 0 for side in SIDES}
    working_sonars = {name: cm / 100 for name, cm in plan['sonar_cm'].items() if cm is not None}
    dt = step_ms/1000
    try:
        progress('已载入虚拟 MCU，正在执行预热和测试周期。')
        for end_ms in range(step_ms, warmup_ms + duration_ms + 1, step_ms):
            if time.monotonic() - clock > 90:
                raise RuntimeError('虚拟测试超过 90 秒，请缩短测试时长或检查程序是否阻塞。')
            test_ms = end_ms - warmup_ms
            active = test_ms > 0
            reached = (dict((s, round(edges * test_ms / duration_ms)) for s, edges in plan['encoders'].items())
                       if active else zero)
            radians = {side: round_count * 2 * math.pi / firmware['encoder_cpr'] for side, round_count in reached.items()}
            frame_index = test_ms // step_ms - 1
            frame = plan['frames'][frame_index] if active and frame_index < len(plan['frames']) else b''
            sensors_enabled = active or not plan['inputs_after_warmup']
            sensors = dict(ir=plan['adc'] if sensors_enabled else [0] * 32,
                           sonar=working_sonars if sensors_enabled else {}, encoder=radians)
            try:
                result = bridge.step(sensors, dt, frame)
            except (OSError, ValueError, RuntimeError) as error:
                raise RuntimeError('虚拟 MCU 执行或收发中断；请检查固件、外设配置和虚拟时间设置。') from error
            raw = bytes(result['uart'])
            if active:
                test_tx += len(raw)
                if show_uart and len(preview) < MAX_TX_PREVIEW:
                    preview += raw[:MAX_TX_PREVIEW - len(preview)]
                if expected and not matched:
                    window = tail + raw
                    matched = expected in window
                    tail = window[-(len(expected)-1):] if len(expected) > 1 else b''
            else:
                startup_tx += len(raw)
            snapshots.append(dict(phase='test' if active else 'warmup', time_ms=round(result['virtual_s']*1000, 3),
                                  pc=result['pc'], motors=result['motors'], sonars=result['sonars'],
                                  encoder_sent_edges=reached, host_to_mcu_bytes=len(frame), mcu_tx_bytes=len(raw)))
        if float(snapshots[-1]['time_ms']) < warmup_ms + duration_ms - .1:
            raise RuntimeError('虚拟 MCU 未推进到请求的时长。')
    finally:
        bridge.close()
    report = dict(format='stm32-robot-firmware-bench', version=1, model='STM32F103C8T6/Renode',
                  step_ms=step_ms, warmup_ms=warmup_ms, duration_ms=duration_ms,
                  sensor_inputs_after_warmup=plan['inputs_after_warmup'],
                  ir=plan['selected_ir'], encoder_test_edges=plan['encoders'], sonar_test_cm=plan['sonar_cm'],
                  uart=dict(peripheral=firmware['vision_uart'], host_to_mcu_bytes=sum(map(len, plan['frames'])),
                            warmup_tx_bytes=startup_tx, test_tx_bytes=test_tx,
                            expected_reply=('matched' if matched else 'not_seen') if expected else 'not_checked'),
                  samples=snapshots)
    return report, preview


def show_report(report, preview):
    final = report['samples'][-1]
    print(f"虚拟时间 {final['time_ms']:.1f} ms，末次采样 PC={final['pc']}。")
    for side, label in zip(SIDES, SIDE_NAMES):
        motor = final['motors'][side]
        duty = motor['duty']
        signal = f'{100*duty:.1f}%' if duty is not None else ('当前复用或 PWM 模式不支持' if motor['fault'] else MODE_NAMES[motor['modes']['pwm']])
        directions = ' / '.join(str(motor[key]) if motor[key] is not None else MODE_NAMES[motor['modes'][key]]
                                for key in ('in1', 'in2'))
        print(f'{label}：PWM {signal}，IN1 / IN2 = {directions}')
    for role, ir in report['ir'].items():
        observation = f"ADC{ir['adc_channel']} 输入 {ir['input_12bit']}" if ir['adc_channel'] is not None else '该脚没有 ADC1 模拟输入'
        print(f"{role}（{ir['pin']}）：数字输入 = {int(ir['gpio_high'])}，{observation}")
    if report['encoder_test_edges'] != dict.fromkeys(SIDES, 0):
        print('编码器注入计数（左 / 右）：' + ' / '.join(str(report['encoder_test_edges'][s]) for s in SIDES))
    for name, counts in final['sonars'].items():
        print(f"超声波 {name}：合格触发 {counts['triggers']} 次，模拟回波开始 {counts['echo_started']} 次")
    uart = report['uart']
    print(f"{uart['peripheral'].upper()}：注入 {uart['host_to_mcu_bytes']} 字节，MCU 测试阶段发出 {uart['test_tx_bytes']} 字节；预期回包" +
          {'matched': '已匹配', 'not_seen': '未出现', 'not_checked': '未指定'}[uart['expected_reply']])
    if preview:
        print(f'仅本地显示测试阶段 TX（最多 {MAX_TX_PREVIEW} 字节）：{preview.hex(" ").upper()}')


def run(args):
    firmware, board = load_setup(args, image_override=args.image)
    plan = build_plan(args, firmware, board)
    report, preview = run_bench(firmware, board, plan, args.show_uart, lambda note: print(note, flush=True))
    show_report(report, preview)
    write_report(args.report, report)
    return 2 if report['uart']['expected_reply'] == 'not_seen' else 0
