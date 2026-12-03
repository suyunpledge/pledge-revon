"""Interpret a paste only when the whole clipboard selection names local files."""
import re
from pathlib import Path

from PySide6.QtCore import QUrl


def _file_path(value, workspace):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        value = value[1:-1]
    if value.lower().startswith('file:'):
        url = QUrl(value)
        if not url.isLocalFile() or url.host().lower() not in ('', 'localhost') or url.hasQuery() or url.hasFragment():
            return None
        if url.host():
            url.setHost('')
        value = url.toLocalFile()
    if not value or value.startswith(('\\\\', '//')) or '\x00' in value:
        return None
    try:
        local = Path(value).expanduser()
        if not local.is_absolute():
            if not workspace or not value.startswith(('./', '.\\', '../', '..\\')):
                return None
            local = Path(workspace) / local
        if workspace and not local.resolve().is_relative_to(Path(workspace).resolve()):
            return None
        return str(local) if local.is_file() else None
    except (OSError, RuntimeError, ValueError):
        return None


def paste_payload(mime, attach, workspace=''):
    if mime is None:
        return {}
    urls = mime.urls() if mime.hasUrls() else []
    fallback = {}  # Let the native editor handle ordinary text and selection/undo.
    if urls:
        if not all(url.isLocalFile() and url.host().lower() in ('', 'localhost') for url in urls):
            return {}
        values = [url.toString(QUrl.ComponentFormattingOption.FullyEncoded) for url in urls]
        if not mime.hasFormat('text/plain'):
            fallback = {'text': '\n'.join(url.toLocalFile() for url in urls)}
    elif attach and mime.hasText():
        raw = mime.text().strip()
        if not raw or len(raw) > 64 * 1024:
            return {}
        values = raw.splitlines()
        if len(values) == 1 and re.fullmatch(r'(?:"[^"]+"\s+)+"[^"]+"', raw):
            values = re.findall(r'"([^"]+)"', raw)
    else:
        return {}
    if attach:
        paths = [_file_path(value, workspace) for value in values]
        if paths and all(paths):
            return {**fallback, 'paths': list(dict.fromkeys(paths))}
    return fallback
