"""Versioned per-user SDK installation. Nothing on this path is chosen by a model."""
from __future__ import annotations

import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from urllib.request import Request
from uuid import uuid4
import zipfile

from revon.http_transport import RequestCancelled, open_response
from .release import VERSION, WHEEL_SHA, WHEEL_SIZE, WHEEL_URL

HERE = Path(__file__).resolve().parent
_LOCK = threading.Lock()
EXTRAS = {'DataQualityTool': 'frames', 'SurvivalTool': 'scientific', 'ROCAnalysisTool': 'numeric'}
PACKS = {'core': (), 'numeric': (), 'scientific': ('numeric',), 'frames': ('numeric',)}


def cache_dir():
    return Path(os.environ['LOCALAPPDATA']) / 'Revon' / 'Research' / 'ToolUniverse' / VERSION


def _python():
    path = Path(os.environ['LOCALAPPDATA']) / 'Programs/Python/Python312/python.exe'
    if not path.is_file():
        raise ValueError('缺少本机 Python 3.12，仍可搜索目录和查看参数。')
    return path


def _check(cancel):
    if cancel.is_set():
        raise RequestCancelled()


def _env(work):
    # Keep SDK workspaces, credentials, .env and third party plugins out of the desktop process.
    keep = ('SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'TEMP', 'TMP', 'COMSPEC', 'PATHEXT',
            'PROCESSOR_ARCHITECTURE', 'NUMBER_OF_PROCESSORS', 'PROGRAMFILES', 'PROGRAMDATA')
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update(PATH=str(_python().parent) + os.pathsep + str(Path(env['SYSTEMROOT']) / 'System32'),
               USERPROFILE=str(work), HOME=str(work), APPDATA=str(work), LOCALAPPDATA=str(work),
               TOOLUNIVERSE_HOME=str(work/'tu'), TOOLUNIVERSE_LIGHT_IMPORT='true',
               TOOLUNIVERSE_LAZY_LOADING='true', TOOLUNIVERSE_CACHE_ENABLED='false',
               TOOLUNIVERSE_CACHE_PERSIST='false', TOOLUNIVERSE_LOG_LEVEL='ERROR',
               HF_HUB_OFFLINE='1', PYTHON_DOTENV_DISABLED='1', OPENBLAS_NUM_THREADS='1',
               OMP_NUM_THREADS='1', UV_HTTP_TIMEOUT='80', UV_HTTP_RETRIES='2')
    return env


def _process(cmd, cancel, work, timeout, *, request=None):
    _check(cancel)
    env = _env(work)
    if request is None:
        env['UV_CACHE_DIR'] = str(Path(os.environ['LOCALAPPDATA']) / 'uv/cache')
    args = json.dumps(request, ensure_ascii=False, allow_nan=False).encode('utf8') if request is not None else b''
    start = time.monotonic()
    with subprocess.Popen([str(a) for a in cmd], shell=False, cwd=work, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
        try:
            while True:
                _check(cancel)
                if time.monotonic() - start > timeout:
                    raise ValueError('ToolUniverse 操作超时。请检查网络或缩小查询范围。')
                try:
                    out, _ = proc.communicate(args, timeout=.18)
                    break
                except subprocess.TimeoutExpired:
                    args = None
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        if proc.returncode:
            raise ValueError('安装依赖失败，请检查网络、磁盘空间和 Python 3.12。' if request is None
                             else '工具执行进程异常退出，请检查参数和运行库。')
        return out


def _wheel(root, cancel, status=lambda _: None):
    target = root / WHEEL_URL.rsplit('/', 1)[1]
    if target.is_file() and target.stat().st_size == WHEEL_SIZE and hashlib.sha256(target.read_bytes()).hexdigest() == WHEEL_SHA:
        return target
    for attempt in range(3):
        _check(cancel)
        try:
            return _download(root, target, cancel, status)
        except (OSError, HTTPException) as exc:
            _check(cancel)
            if attempt == 2 or getattr(exc, 'code', 500) in (400, 401, 403, 404):
                raise ValueError('未能下载官方 ToolUniverse 安装包。请检查 PyPI 连接。') from exc
            status('连接中断，正在重试下载…')
            if cancel.wait(1 + attempt):
                raise RequestCancelled()


def _download(root, target, cancel, status):
    tmp = None
    try:
        request = Request(WHEEL_URL, headers={'User-Agent': 'RevonResearch/1.0'})
        with tempfile.NamedTemporaryFile(dir=root, suffix='.partial', delete=False) as out:
            tmp = Path(out.name)
            digest = hashlib.sha256()
            with open_response(request, timeout=45, cancel_event=cancel) as response:
                while chunk := response.read(128 * 1024):
                    _check(cancel)
                    if out.tell() + len(chunk) > WHEEL_SIZE:
                        raise ValueError('ToolUniverse 安装包长度异常。')
                    digest.update(chunk)
                    out.write(chunk)
                    if out.tell() % (1024 * 1024) == 0:
                        status(f'下载 ToolUniverse · {100 * out.tell() // WHEEL_SIZE}%')
        if tmp.stat().st_size < WHEEL_SIZE:
            raise HTTPException('Incomplete wheel')
        if digest.hexdigest() != WHEEL_SHA:
            raise ValueError('ToolUniverse 安装包校验未通过，已放弃下载。')
        os.replace(tmp, target)
        return target
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def _signature(pack):
    return hashlib.sha256((HERE/(pack + '.lock')).read_bytes() + WHEEL_SHA.encode()).hexdigest()[:16]


def _path(root, pack):
    return root / (pack + '-' + _signature(pack))


def ready(root=None, pack='core'):
    path = _path(root or cache_dir(), pack)
    return (path/'.complete').is_file() and (pack != 'core' or (path/'tooluniverse/execute_function.py').is_file())


def _prepare(root, pack, cancel, status):
    current = _path(root, pack)
    if ready(root, pack):
        return current
    _check(cancel)
    wheel = None
    if pack == 'core':
        status('下载并校验 ToolUniverse ' + VERSION)
        wheel = _wheel(root, cancel, status)
    _check(cancel)
    status('准备 ToolUniverse ' + {'core':'基础运行库', 'numeric':'数值计算', 'frames':'表格分析', 'scientific':'科学计算'}[pack])
    with tempfile.TemporaryDirectory(dir=root, prefix='.install-', ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        destination = work/'packages'
        uv = Path.home()/'.local/bin/uv.exe'
        if uv.is_file():
            cmd = [uv, '--no-config', 'pip', 'install', '--python', _python(), '--link-mode', 'copy']
        else:
            cmd = [_python(), '-I', '-m', 'pip', '--isolated', '--disable-pip-version-check', 'install', '--no-compile']
        cmd.extend(['--no-deps', '--require-hashes', '--only-binary=:all:', '--index-url', 'https://pypi.org/simple',
                    '--target', destination, '-r', HERE/(pack + '.lock')])
        _process(cmd, cancel, work, 420)
        if wheel:
            with zipfile.ZipFile(wheel) as z:
                for name in z.namelist():
                    if name.startswith(('tooluniverse/', f'tooluniverse-{VERSION}.dist-info/')):
                        _check(cancel)
                        if not (destination/name).resolve().is_relative_to(destination):
                            raise ValueError('安装包路径无效。')
                        z.extract(name, destination)
        _check(cancel)
        (destination/'.complete').write_text(VERSION, encoding='ascii')
        if not ready(root, pack):
            if current.exists():
                # Preserve an incomplete install for diagnosis. Never replace another user's files.
                if current.is_symlink() or not current.resolve().is_relative_to(root):
                    raise ValueError('运行库目录异常。')
                current.rename(root/('.incomplete-' + uuid4().hex))
            try:
                destination.rename(current)
            except FileExistsError:
                if not ready(root, pack):
                    raise
    return current


def prepare(cancel, *, extra=None, root=None, status=lambda _: None):
    root = (root or cache_dir()).resolve()
    _python()
    if extra is not None and extra not in PACKS:
        raise ValueError('未知依赖包。')
    _check(cancel)
    while not _LOCK.acquire(timeout=.2):
        _check(cancel)
    try:
        root.mkdir(parents=True, exist_ok=True)
        packs = ['core'] + ([*PACKS[extra], extra] if extra else [])
        return [_prepare(root, p, cancel, status) for p in packs]
    finally:
        _LOCK.release()


def execute(config, arguments, cancel, *, root=None, status=lambda _: None):
    home = root or cache_dir()
    paths = prepare(cancel, root=home, extra=EXTRAS.get(config['type']), status=status)
    _check(cancel)
    status('执行 ' + config['name'])
    with tempfile.TemporaryDirectory(dir=home, prefix='.run-', ignore_cleanup_errors=True) as tmp:
        request = {'config': config, 'arguments': arguments, 'packages': [str(p) for p in paths]}
        raw = _process([_python(), '-I', '-S', '-B', '-X', 'utf8', HERE/'worker.py'],
                       cancel, Path(tmp), 55, request=request)
    _check(cancel)
    try:
        result = json.loads(raw)
        if result.get('name') != config['name'] or (result.get('ok') and result.get('registered') != 1):
            raise ValueError()
    except (ValueError, AttributeError, RecursionError) as exc:
        raise ValueError('ToolUniverse 回执不完整，请检查本机运行库。') from exc
    if not result.get('ok'):
        raise ValueError(result.get('error') or 'ToolUniverse 未取回有效结果。')
    return result['data']
