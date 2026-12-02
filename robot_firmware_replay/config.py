"""Configuration and on-disk firmware validation for the STM32F103C8T6."""
import json
import re
import struct

from .bridge import SIGNAL_ROLE
from .firmware.pins import resolve_pin

FLASH_START, FLASH_END, SRAM_START, SRAM_END = 0x08000000, 0x08010000, 0x20000000, 0x20005000

def read_object(path):
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict):
        raise ValueError('需要 JSON 对象')
    return data


def validate_image(path, config):
    length = path.stat().st_size
    if not length:
        raise ValueError('文件为空，请提供已编译的 F103 镜像。')
    suffix = path.suffix.lower()
    if suffix in ('.elf', '.axf'):
        with path.open('rb') as image:
            raw = image.read(52)
            if (len(raw) < 52 or raw[:6] != b'\x7fELF\x01\x01' or
                    struct.unpack_from('<HH', raw, 16) != (2, 40)):
                raise ValueError('不是 32 位小端 ARM ELF 可执行文件；请从 STM32 工程重新导出。')
            entry, header_offset = struct.unpack_from('<II', raw, 24)
            header_size, count = struct.unpack_from('<HH', raw, 42)
            if not count or header_size != 32 or header_offset < 52 or header_offset + header_size * count > length:
                raise ValueError('ELF 程序段表不完整；请重新编译。')
            image.seek(header_offset)
            loadable = False
            for _ in range(count):
                kind, offset, _, _, filesz, memsz, _, _ = struct.unpack('<8I', image.read(header_size))
                if kind == 1 and filesz:
                    if filesz > memsz or offset + filesz > length:
                        raise ValueError('ELF 的加载段越出了文件或目标内存段。')
                    loadable = True
            if not loadable:
                raise ValueError('ELF 中没有可加载的程序数据。')
        return f'ARM ELF，入口 0x{entry:08X}；运行情况需实际验证'
    if suffix == '.hex':
        if length > 2 * 1024 * 1024:
            raise ValueError('HEX 超过 2 MiB；请核对是否导出了 F103 的程序。')
        eof = False
        data_count = 0
        for i, line in enumerate(path.read_text(encoding='ascii').splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            if eof or not re.fullmatch(r':(?:[0-9a-fA-F]{2}){5,}', line):
                raise ValueError(f'第 {i} 行不是有效的 Intel HEX 记录。')
            record = bytes.fromhex(line[1:])
            size, kind = record[0], record[3]
            if size + 5 != len(record) or sum(record) % 256 or kind > 5:
                raise ValueError(f'第 {i} 行长度、类型或校验和不正确。')
            if kind and (size != {1: 0, 2: 2, 3: 4, 4: 2, 5: 4}[kind] or any(record[1:3])):
                raise ValueError(f'第 {i} 行扩展或结束记录不正确。')
            eof = kind == 1
            if kind == 0:
                data_count += size
        if not eof or not data_count:
            raise ValueError('HEX 缺少数据或结束记录；请重新导出。')
        return f'Intel HEX，共 {data_count} 字节数据，记录校验通过'
    if suffix == '.bin':
        address = int(str(config.get('bin_address')), 0)
        if address < FLASH_START or address + length > FLASH_END or address % 128:
            raise ValueError('BIN 地址须在 64 KiB Flash 内、按 128 字节对齐，并能容纳整个镜像。')
        if length < 8:
            raise ValueError('BIN 长度不足 8 字节，缺少初始栈和复位向量。')
        with path.open('rb') as image:
            sp, pc = struct.unpack('<II', image.read(8))
        if not SRAM_START < sp <= SRAM_END or sp % 4:
            raise ValueError(f'BIN 栈指针 0x{sp:08X} 超出 F103 20 KiB SRAM，或未按字对齐。')
        physical_pc = (pc & ~1) + (FLASH_START if pc < FLASH_START else 0)
        if not pc & 1 or not address <= physical_pc < address + length:
            raise ValueError(f'BIN 复位入口 0x{pc:08X} 不在已加载镜像内，或没有 Thumb 位。')
        return f'BIN，加载 0x{address:08X}，栈和复位向量合理'
    raise ValueError('支持已编译的 ELF / AXF / HEX / BIN；C 源文件需先编译。')


def load_setup(args, *, image_override=None):
    firmware = read_object(args.firmware_config)
    board = read_object(args.board_config)
    if board.get('mcu') != 'STM32F103C8T6':
        raise ValueError('当前台架只支持 STM32F103C8T6，请检查板卡配置。')
    bindings = board.get('bindings')
    if not isinstance(bindings, dict):
        raise ValueError('板卡 JSON 需要 bindings 对象。')
    used, resolved = {}, {}
    for role, pin in bindings.items():
        if (not SIGNAL_ROLE.fullmatch(role) or not isinstance(pin, str)
                or role.startswith('ir') and int(role[2:]) >= 32):
            raise ValueError(f'无效的外设角色或引脚设置：{role}')
        gpio = resolve_pin(pin, str(board.get('mcu_reference', '')))
        if gpio in used:
            raise ValueError(f'{gpio} 重复绑定：{used[gpio]}、{role}；请为各外设分别绑定。')
        used[gpio] = role
        resolved[role] = gpio
    if image_override is not None:
        path = image_override.resolve()
    else:
        image = firmware.get('image')
        if not isinstance(image, str) or not image.strip():
            raise ValueError('请用 --image 指定已编译镜像，或在固件 JSON 设置 image。')
        path = (args.firmware_config.resolve().parent / image).resolve()
    if not path.is_file():
        raise ValueError('找不到指定的固件镜像。')
    renode = firmware.get('renode', '')
    if not isinstance(renode, str):
        raise ValueError('固件 JSON 的 renode 必须是路径字符串。')
    if renode:
        firmware['renode'] = str((args.firmware_config.resolve().parent / renode).resolve())
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('固件镜像超过 16 MiB，请检查构建产物。')
    validate_image(path, firmware)
    mips, cpr = firmware.get('cpu_mips', 8), firmware.get('encoder_cpr')
    threshold, signs = firmware.get('ir_threshold'), firmware.get('motor_signs')
    if (type(mips) not in (int, float) or not 0 < mips <= 0xffffffff or mips != int(mips) or
            type(cpr) is not int or not 1 <= cpr <= 1_000_000_000 or
            type(threshold) not in (int, float) or not 0 <= threshold <= 1 or
            not isinstance(signs, list) or len(signs) != 2 or any(type(s) is not int or s not in (-1, 1) for s in signs)):
        raise ValueError('请检查 CPU 指令率、编码器计数、红外阈值和电机方向。')
    if firmware.get('vision_uart') not in ('usart1', 'usart2', 'usart3'):
        raise ValueError('固件 JSON 的 vision_uart 必须是 usart1、usart2 或 usart3。')
    return dict(firmware, image=str(path)), dict(board, bindings=resolved)
