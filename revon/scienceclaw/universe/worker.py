"""Single request, one trusted SDK class, one JSON receipt. Invoked with python -I -S."""
import asyncio
import contextlib
import inspect
import ipaddress
import json
import os
from pathlib import Path
import socket
import sys
import urllib.request
from urllib.parse import urlsplit


def _limits(offline):
    work = Path.cwd().resolve()
    proxy_addresses = set()
    for protocol, url in urllib.request.getproxies().items():
        if protocol in ('http', 'https'):
            proxy = urlsplit(url)
            if proxy.hostname in ('127.0.0.1', '::1', 'localhost') and proxy.port:
                proxy_addresses.update((ip, proxy.port) for ip in ('127.0.0.1', '::1'))
    discovery = work.parent / 'compiler' / 'discovery'
    def guard(event, args):
        if event in ('subprocess.Popen', 'os.system', 'os.startfile', 'os.exec', 'os.spawn'):
            raise PermissionError('Child processes disabled')
        if event == 'socket.connect' and args[0].family in (socket.AF_INET, socket.AF_INET6):
            address = ipaddress.ip_address(args[1][0])
            if offline or ((not address.is_global or address.is_multicast) and args[1][:2] not in proxy_addresses):
                raise PermissionError('Only public database addresses are permitted')
        if event == 'open' and isinstance(args[0], (str, bytes)) and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            path = Path(os.fsdecode(args[0])).resolve()
            if not path.is_relative_to(work) and not path.is_relative_to(discovery):
                raise PermissionError('Writing outside the temporary directory is disabled')
    sys.addaudithook(guard)


def execute(job):
    config, arguments = job['config'], job['arguments']
    name = config['name']
    sys.path[:0] = job['packages']
    _limits(config['type'] in {'ScientificCalculatorTool', 'PowerAnalysisTool', 'MetaAnalysisTool',
                               'DataQualityTool', 'ROCAnalysisTool', 'SurvivalTool'})
    os.environ['TOOLUNIVERSE_TMPDIR'] = str(Path.cwd().parent / 'compiler')
    from tooluniverse.execute_function import ToolUniverse
    from tooluniverse.tool_registry import lazy_import_tool
    os.environ['TOOLUNIVERSE_TMPDIR'] = str(Path.cwd() / 'data')
    from jsonschema import Draft7Validator

    cls = lazy_import_tool(config['type'])
    if not cls:
        raise ValueError('当前 SDK 缺少该工具的适配器。')
    engine = ToolUniverse(tool_files={}, keep_default_tools=False, load_workspace=False, log_level='ERROR')
    engine.register_custom_tool(cls, tool_name=config['type'], tool_config=config)
    if list(engine.all_tool_dict) != [name]:
        raise ValueError('工具注册状态异常。')
    schema = config['parameter']
    error = next(Draft7Validator(schema).iter_errors(arguments), None)
    if error:
        location = '.'.join(map(str, error.path)) or 'arguments'
        raise ValueError('参数 ' + location[:80] + ' 不符合要求，请按 science_info 的参数规格重试。')
    result = engine.run({'name': name, 'arguments': arguments})
    if inspect.isawaitable(result):
        result = asyncio.run(result)
    if result is None:
        raise ValueError('来源没有返回有效结果。')
    if isinstance(result, dict) and (result.get('status') in ('error','failed','failure') or result.get('error')
                                     or result.get('success') is False or result.get('ok') is False):
        raise ValueError('来源返回错误。' + str(result.get('error') or result.get('message') or '')[:280])
    return {'name': name, 'registered': len(engine.all_tool_dict), 'ok': True, 'data': result}


def main():
    job = json.load(sys.stdin)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = execute(job)
            data = json.dumps(result, ensure_ascii=False, allow_nan=False, default=str, separators=(',', ':'))
            if len(data.encode('utf-8')) > 2_000_000:
                raise ValueError('返回结果超过 2 MB，请缩小查询范围或减少条数。')
    except Exception as exc:
        data = json.dumps({'name': job['config']['name'], 'ok': False,
                           'error': f'{type(exc).__name__} · {str(exc)[:350]}'}, ensure_ascii=False)
    sys.stdout.write(data)


if __name__ == '__main__':
    main()
