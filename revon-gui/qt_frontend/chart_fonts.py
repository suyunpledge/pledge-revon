"""Reuse Matplotlib's generated font list across installed Windows app processes."""
from functools import cache
import hashlib
import os
from pathlib import Path
import re
import sys


def _font_inventory(mpl):
    import winreg

    # Matplotlib discovers Windows fonts through these keys. Include file metadata
    # so replacing a registered font in place also invalidates the index.
    registry = r'SOFTWARE\Microsoft\Windows'
    system_dir = Path(os.environ['WINDIR']) / 'Fonts'
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry + r'\CurrentVersion\Explorer\Shell Folders') as key:
            system_dir = Path(winreg.QueryValueEx(key, 'Fonts')[0])
    except FileNotFoundError:
        pass
    user_dirs = [Path.home() / 'AppData' / scope / 'Microsoft/Windows/Fonts' for scope in ('Local', 'Roaming')]
    paths = set()
    if not os.getenv('MPL_IGNORE_SYSTEM_FONTS'):
        for hive, bases in ((winreg.HKEY_LOCAL_MACHINE, [system_dir]), (winreg.HKEY_CURRENT_USER, user_dirs)):
            for branch in (registry + r' NT\CurrentVersion\Fonts', registry + r'\CurrentVersion\Fonts'):
                try:
                    with winreg.OpenKey(hive, branch) as key:
                        for i in range(winreg.QueryInfoKey(key)[1]):
                            _, font, _ = winreg.EnumValue(key, i)
                            if isinstance(font, str):
                                paths.update(base / font for base in bases)
                except FileNotFoundError:
                    continue
    bundled = Path(mpl.get_data_path()) / 'fonts'
    for family in ('ttf', 'afm', 'pdfcorefonts'):
        paths.update((bundled / family).rglob('*'))
    state = hashlib.sha256(mpl.__version__.encode())
    for path in sorted(paths):
        try:
            stat = path.stat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        state.update(os.fsencode(str(path).casefold()) + b'\0')
        state.update(f'{stat.st_size}:{stat.st_mtime_ns}\n'.encode())
    return state.hexdigest().encode()


def _restore(record, inventory, temporary):
    # Only the generated font list crosses the private PyInstaller config boundary.
    try:
        with record.open('rb') as stream:
            if os.fstat(stream.fileno()).st_size > 16 * 1024 * 1024:
                return None
            signature, name, checksum, data = stream.read().split(b'\n', 3)
        if (signature == inventory and re.fullmatch(rb'fontlist-v[0-9.]+\.json', name)
                and hashlib.sha256(data).hexdigest().encode() == checksum):
            (temporary / name.decode('ascii')).write_bytes(data)
            return data
    except (OSError, ValueError):
        pass
    return None


@cache
def load_font_manager():
    import matplotlib

    if 'matplotlib.font_manager' in sys.modules:
        from matplotlib import font_manager
        return font_manager

    record = None
    if sys.platform == 'win32' and getattr(sys, 'frozen', False) and os.getenv('LOCALAPPDATA'):
        try:
            inventory = _font_inventory(matplotlib)
            temporary = Path(matplotlib.get_cachedir())
            record = Path(os.environ['LOCALAPPDATA']) / 'revon/cache/chart-fonts' / 'index'
            restored = _restore(record, inventory, temporary)
        except (KeyError, OSError, ValueError):
            record = None

    from matplotlib import font_manager

    if record is not None:
        name = f'fontlist-v{font_manager.FontManager.__version__}.json'
        try:
            data = (temporary / name).read_bytes()
            if data != restored:
                from revon.change_review import atomic_bytes
                checksum = hashlib.sha256(data).hexdigest().encode()
                atomic_bytes(record, b'\n'.join((inventory, name.encode('ascii'), checksum, data)))
        except OSError:
            pass  # Read-only profiles and concurrent cache replacement can still draw.
    return font_manager


if __name__ == '__main__':
    # The installer only builds a font catalogue. Set this before Matplotlib
    # imports NumPy so OpenBLAS doesn't allocate a worker pool for that scan.
    os.environ['OPENBLAS_NUM_THREADS'] = '1'
    load_font_manager()
