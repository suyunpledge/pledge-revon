"""Resolve completed media receipts to files inside the originating workspace."""
from pathlib import Path

from PySide6.QtCore import QUrl
from revon.secrets import assert_public_path
from .local_tool_runtime import ToolFailure, workspace_path

MEDIA_TYPES = {'.jpg': 'image', '.jpeg': 'image', '.png': 'image', '.gif': 'image',
               '.webp': 'image', '.mp4': 'video', '.webm': 'video'}


def outputs(name, result):
    if name == 'keystone_model3d_build' and result.get('ok') is True:
        meta = result.get('meta') or {}
        preview = meta.get('preview')
        return [preview] if (meta.get('checks_passed') is True and isinstance(preview, str)
                             and preview.endswith('.preview.png')) else []
    if name not in {'keystone_generate_image', 'keystone_generate_video', 'keystone_inspect_image_layout',
                    'keystone_inspect_image_space',
                    'keystone_remove_extra_image_object', 'keystone_verify_selection_pixels'} or result.get('ok') is not True:
        return []
    return [path for path in result.get('files', []) if isinstance(path, str)]


def resolve_outputs(root, candidates, *, uploads=None, folder=None):
    files = {}
    for candidate in candidates:
        try:
            if candidate in (uploads or {}):
                from .work_png import preview
                path = preview(folder, root, candidate, uploads[candidate])
                name = Path(uploads[candidate]).name
            else:
                path = workspace_path(root, candidate)
                name = path.name
            kind = MEDIA_TYPES.get(path.suffix.lower())
            if kind and path.is_file():
                assert_public_path(path)
                files[path] = {'name': name, 'url': QUrl.fromLocalFile(str(path)).toString(), 'kind': kind}
        except (ToolFailure, ValueError, OSError):
            continue
    return list(files.values())
