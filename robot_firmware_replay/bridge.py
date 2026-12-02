"""Run one independent Renode session and exchange peripheral samples."""
from pathlib import Path
import atexit
from contextlib import suppress
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from .firmware.pins import resolve_pin

MODEL_DIR = Path(__file__).resolve().parent / 'firmware'
PERIPHERAL_FIELDS = ('vision_uart', 'encoder_cpr', 'ir_threshold', 'motor_signs', 'cpu_mips')
SIGNAL_ROLE = re.compile(r'(?:left|right)_(?:pwm|in[12])|encoder_(?:left|right)_[ab]|'
                         r'gripper_(?:close|lift)|ir[0-9]+|sonar_[A-Za-z][A-Za-z0-9_]*_(?:trig|echo)')


def peripheral_snapshot(config, bindings):
    """Describe the settings consumed by the virtual chip, without local metadata."""
    return dict(model='STM32F103C8T6',
                bindings={role: gpio for role, gpio in bindings.items() if SIGNAL_ROLE.fullmatch(role)},
                vision_uart=config['vision_uart'],
                encoder_cpr=config['encoder_cpr'],
                ir_threshold=config['ir_threshold'],
                motor_signs=list(config['motor_signs']),
                cpu_mips=int(config.get('cpu_mips', 8)))


class RenodeLaunchFailed(RuntimeError):
    pass


class RenodeConnectionClosed(RuntimeError):
    pass


def find_renode(setting=''):
    candidates = (setting, os.environ.get('RENODE'), shutil.which('Renode.exe'), shutil.which('renode'))
    for item in candidates:
        if item and Path(item).is_file():
            return str(Path(item).resolve())
    raise FileNotFoundError('找不到 Renode。请设置 RENODE、PATH 或固件配置中的 renode。')


class FirmwareBridge:
    def __init__(self, config, board, *, normalized_ir=False):
        self.config = config
        image = Path(config['image'])
        executable = find_renode(config.get('renode', ''))
        bindings = {role: resolve_pin(pin, board.get('mcu_reference', '')) for role, pin in board['bindings'].items()}
        self.peripherals = peripheral_snapshot(config, bindings)
        self._temporary = tempfile.TemporaryDirectory(prefix='stm32-robot-replay-')
        self.folder = Path(self._temporary.name)
        self.process = self.socket = self.stream = None
        atexit.register(self.close)
        try:
            self._launch(image, executable, bindings, normalized_ir)
        except BaseException:
            self.close()
            raise

    def _launch(self, image, executable, bindings, normalized_ir):
        for name in ('f103.repl', 'MoonlightSTM32Timer.cs', 'MoonlightSTM32ADC.cs',
                     'MoonlightSTM32USART.cs', 'pins.py', 'rcc.py', 'server.py'):
            path = MODEL_DIR / name
            shutil.copyfile(path, self.folder/path.name)
        platform = (self.folder/'f103.repl').read_text(encoding='utf-8')
        platform = platform.replace('"rcc.py"', '"'+(self.folder/'rcc.py').as_posix()+'"')
        platform = platform.replace('PerformanceInMips: 8', 'PerformanceInMips: '+str(self.peripherals['cpu_mips']))
        (self.folder/'f103.repl').write_text(platform, encoding='utf-8')
        suffix = image.suffix.lower()
        shutil.copyfile(image, self.folder/('firmware'+suffix))
        session = dict(self.config, bindings=bindings, normalized_ir=normalized_ir)
        (self.folder/'session.json').write_text(json.dumps(session), encoding='utf-8')
        load = {'.elf':'LoadELF', '.axf':'LoadELF', '.hex':'LoadHEX', '.bin':'LoadBinary'}[suffix]
        lines = ['include @MoonlightSTM32Timer.cs', 'include @MoonlightSTM32ADC.cs',
                 'include @MoonlightSTM32USART.cs', 'mach create',
                 'machine LoadPlatformDescription @f103.repl', f'sysbus {load} @firmware{suffix}']
        if suffix == '.bin':
            address = int(str(self.config['bin_address']), 0)
            lines[-1] += ' '+hex(address)
            vectors = image.read_bytes()[:8]
            lines.extend(['sysbus WriteDoubleWord 0xE000ED08 '+hex(address), 'sysbus.cpu SP '+hex(int.from_bytes(vectors[:4],'little')), 'sysbus.cpu PC '+hex(int.from_bytes(vectors[4:],'little'))])
        lines.extend(['logLevel 3', 'include @server.py'])
        (self.folder/'run.resc').write_text('\n'.join(lines)+'\n', encoding='utf-8')
        self.log = (self.folder/'renode.log').open('wb')
        env = dict(os.environ, STM32_ROBOT_REPLAY_SESSION=str(self.folder))
        try:
            self.process = subprocess.Popen([executable, '--disable-xwt', '--console', '--plain', str(self.folder/'run.resc')],
                cwd=self.folder, env=env, stdin=subprocess.PIPE, stdout=self.log, stderr=self.log,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        except OSError as error:
            raise RenodeLaunchFailed('无法启动 Renode。') from error
        deadline = time.monotonic()+35
        while not (self.folder/'port').exists():
            startup_log = (self.folder/'renode.log').read_text(encoding='utf-8', errors='replace')
            if self.process.poll() is not None or time.monotonic() > deadline or 'There was an error' in startup_log:
                self.log.flush()
                raise RenodeLaunchFailed('Renode 未能载入镜像，或虚拟芯片未就绪。请核对 Renode 版本和固件格式。')
            time.sleep(.1)
        self.socket = socket.create_connection(('127.0.0.1', int((self.folder/'port').read_text())), timeout=10)
        self.stream = self.socket.makefile('rwb')

    def step(self, sensors, dt, uart=b''):
        packet = {key:sensors[key] for key in ('ir','sonar','encoder')}
        packet.update(dt=dt, uart=list(uart))
        self.stream.write((json.dumps(packet)+'\n').encode('ascii'))
        self.stream.flush()
        line = self.stream.readline()
        if not line:
            raise RenodeConnectionClosed('Renode执行连接已关闭。')
        result = json.loads(line)
        if 'error' in result:
            raise RuntimeError(result['error'])
        return result

    def close(self):
        if self.socket:
            with suppress(OSError):
                self.socket.shutdown(socket.SHUT_RDWR)
            if self.stream:
                with suppress(OSError):
                    self.stream.close()
            with suppress(OSError):
                self.socket.close()
            self.stream = None
            self.socket = None
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
        if self.process and self.process.stdin:
            self.process.stdin.close()
        if hasattr(self, 'log'):
            self.log.close()
        if self._temporary:
            self._temporary.cleanup()
            self._temporary = None
        atexit.unregister(self.close)
