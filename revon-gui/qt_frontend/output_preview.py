"""Resolve completed media receipts to files inside the originating workspace."""
from pathlib import Path
import re

from PySide6.QtCore import QUrl
from revon.secrets import assert_public_path
from .local_tool_runtime import ToolFailure, workspace_path

MEDIA_TYPES = {'.jpg': 'image', '.jpeg': 'image', '.png': 'image', '.gif': 'image',
               '.webp': 'image', '.mp4': 'video', '.webm': 'video'}


def outputs(name, result):
    if name in ('keystone_model3d_build','keystone_model3d_blender') and result.get('ok') is True:
        meta = result.get('meta') or {}
        preview = meta.get('preview')
        if not isinstance(preview,str) or not preview.endswith('.preview.png'):
            return []
        if meta.get('checks_passed') is not True:
            return [preview] if name=='keystone_model3d_blender' else []
        info=meta.get('model3d') or {}
        path,digest=meta.get('model_path'),info.get('sha256')
        if name=='keystone_model3d_build':
            glb=next((f for f in meta.get('files',[]) if f.get('format')=='glb'
                      and f.get('reread_ok') is True),{})
            path,digest=glb.get('path'),glb.get('sha256')
        if (isinstance(path,str) and path.lower().endswith('.glb') and
                Path(path).with_suffix('.preview.png')==Path(preview) and
                isinstance(digest,str) and re.fullmatch(r'[0-9a-f]{64}',digest) and
                type(info.get('triangles')) is int and 0<info['triangles']<=500_000):
            return [{'poster':preview,'modelPath':path,'modelDigest':digest,
                     'triangles':info['triangles']}]
        return [preview]
    if name not in {'keystone_generate_image', 'keystone_generate_video', 'keystone_inspect_image_layout',
                    'keystone_inspect_image_space',
                    'keystone_remove_extra_image_object', 'keystone_verify_selection_pixels'} or result.get('ok') is not True:
        return []
    return [path for path in result.get('files', []) if isinstance(path, str)]


def resolve_outputs(root, candidates, *, uploads=None, folder=None):
    files = {}
    for candidate in candidates:
        try:
            model={}
            if isinstance(candidate,dict):
                model={k:candidate[k] for k in ('modelPath','modelDigest','triangles') if k in candidate}
                candidate=candidate.get('poster')
            if not isinstance(candidate,str):
                continue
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
                files[path] = {'name': name, 'url': QUrl.fromLocalFile(str(path)).toString(), 'kind': kind, **model}
        except (ToolFailure, ValueError, OSError):
            continue
    return list(files.values())
