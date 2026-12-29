"""Lazy data boundary for the desktop's verified GLB preview."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl, Qt

from revon.secrets import read_public_bytes
from .local_tool_runtime import workspace_path

MAX_BYTES = 32 * 1024 * 1024
MAX_TEXELS = 12_000_000


def _native_bytes(raw):
    """Only the current, self-contained static export may enter the native importer."""
    if len(raw)<28 or struct.unpack_from("<III",raw)!=(0x46546C67,2,len(raw)):
        raise ValueError("GLB 文件头无效。")
    n,kind=struct.unpack_from("<II",raw,12)
    if n>4*1024*1024 or n+28>len(raw) or kind!=0x4e4f534a:
        raise ValueError("GLB 描述区无效或过大。")
    tree=json.loads(raw[20:20+n])
    size,btype=struct.unpack_from("<II",raw,20+n)
    if n+28+size != len(raw) or btype!=0x004e4942:
        raise ValueError("仅支持包含一个二进制区的 GLB。")

    def validate(node):
        if isinstance(node,dict):
            if "uri" in node or "url" in node or "sparse" in node:
                raise ValueError("仅预览内嵌资源的静态模型。")
            for value in node.values():
                validate(value)
        elif isinstance(node,list):
            for value in node:
                validate(value)
    validate(tree)
    if (len(tree.get("buffers",()))!=1 or tree.get("animations") or tree.get("skins") or
            len(tree.get("nodes",()))>1024 or len(tree.get("images",()))>32):
        raise ValueError("当前预览仅支持常规大小的静态 GLB。")
    if tree.get('images'):
        from PIL import Image
        total=0
        for image in tree["images"]:
            index=image.get("bufferView")
            if (type(index) is not int or not 0<=index<len(tree["bufferViews"]) or
                    image.get("mimeType") not in ("image/png","image/jpeg")):
                raise ValueError("贴图应为内嵌 PNG 或 JPEG。")
            buf=tree["bufferViews"][index]
            start,length=buf.get("byteOffset",0),buf.get("byteLength")
            if (buf.get("buffer")!=0 or type(start) is not int or type(length) is not int
                    or start<0 or length<=0 or start+length>size):
                raise ValueError("GLB 贴图范围无效。")
            offset=n+28+start
            with Image.open(BytesIO(raw[offset:offset+length]),formats=("PNG","JPEG")) as tex:
                total+=tex.width*tex.height
                if total>MAX_TEXELS or getattr(tex,"is_animated",False):
                    raise ValueError("模型贴图过大，请使用四视图。")
                tex.verify()
    # RuntimeLoader may fill a missing colour stream with black when a
    # neighbouring primitive uses vertex colours. Add the glTF neutral
    # factor only to this private preview. The verified export stays intact.
    streams=[p['attributes'] for m in tree.get('meshes',[]) for p in m['primitives']]
    if not any("COLOR_0" in a for a in streams) or all("COLOR_0" in a for a in streams):
        return raw
    data=bytearray(raw[28+n:])
    shared={}
    for attrs in streams:
        if "COLOR_0" in attrs:
            continue
        pos=attrs["POSITION"]
        if type(pos) is not int or not 0<=pos<len(tree["accessors"]):
            raise ValueError("模型位置索引不正确。")
        count=tree['accessors'][pos]['count']
        if type(count) is not int or not 0<count<=1_000_000:
            raise ValueError("模型超出预览限制。")
        if count not in shared:
            if len(data)+4*count>MAX_BYTES or len(data)-size+4*count>4_000_000:
                raise ValueError("顶点数据过大，保留四视图。")
            shared[count]=len(tree['accessors'])
            tree['accessors'].append(dict(bufferView=len(tree['bufferViews']),componentType=5121,
                                          normalized=True,count=count,type='VEC4'))
            tree['bufferViews'].append(dict(buffer=0,byteOffset=len(data),byteLength=4*count,target=34962))
            data.extend(b"\xff"*(count*4))
        attrs["COLOR_0"]=shared[count]
    tree['buffers'][0]['byteLength']=len(data)
    header=json.dumps(tree,ensure_ascii=False,separators=(',',':')).encode()
    header+=b' '*(-len(header)%4)
    return (struct.pack("<5I",0x46546c67,2,28+len(header)+len(data),len(header),0x4e4f534a)
            +header+struct.pack("<II",len(data),0x004e4942)+data)


def _snapshot(root, item):
    path=workspace_path(root,item["modelPath"])
    if path.suffix.casefold()!=".glb":
        raise ValueError("仅支持本地 GLB。")
    raw=read_public_bytes(path,root=Path(root),limit=MAX_BYTES)
    if sha256(raw).hexdigest()!=item["modelDigest"]:
        raise ValueError("模型已被修改，请重新核验。")
    prepared=_native_bytes(raw)
    temp=TemporaryDirectory(prefix="revon-preview-",ignore_cleanup_errors=True)
    try:
        asset=Path(temp.name)/"verified.glb"
        asset.write_bytes(prepared)
        return temp,QUrl.fromLocalFile(str(asset)).toString()
    except Exception:
        temp.cleanup()
        raise


class ModelPreview(QObject):
    changed = Signal()
    _finished = Signal(int,object)

    def __init__(self,workbench):
        super().__init__(workbench)
        self._owner=workbench
        self._pool=None
        self._future=None
        self._ticket=0
        self._temp=None
        self._url=self._problem=""
        self._stopped=False
        self._finished.connect(self._ready,Qt.QueuedConnection)
        workbench.previewChanged.connect(self.close)

    url=Property(str,lambda self:self._url,notify=changed)
    problem=Property(str,lambda self:self._problem,notify=changed)

    @Slot()
    def close(self):
        self._ticket+=1
        if self._future:
            self._future.cancel()
            self._future=None
        old,self._temp=self._temp,None
        self._url=self._problem=""
        self.changed.emit()
        if old:
            old.cleanup()

    @Slot(int)
    def openAt(self,index):
        self.close()
        files=self._owner.previewFiles
        if (self._stopped or not 0<=index<len(files) or not files[index].get("modelDigest")
                or self._owner.sideTool!="preview" or not self._owner.browserVisible):
            return
        item=files[index].copy()
        ticket=self._ticket
        if self._pool is None:
            self._pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="model-preview")
        self._future=self._pool.submit(_snapshot,self._owner.workspace,item)
        def done(future):
            try:
                self._finished.emit(ticket,future)
            except RuntimeError:
                # Window has already been destroyed; no new GUI work.
                pass
        self._future.add_done_callback(done)

    @Slot(int,object)
    def _ready(self,ticket,future):
        if ticket!=self._ticket or self._stopped:
            if not future.cancelled() and future.exception() is None:
                future.result()[0].cleanup()
            return
        self._future=None
        try:
            self._temp,self._url=future.result()
        except ValueError as exc:
            self._problem=str(exc)
        except Exception:
            self._problem="无法载入该模型，已保留四视图。"
        self.changed.emit()

    def shutdown(self):
        self._stopped=True
        self.close()
        if self._pool:
            self._pool.shutdown(wait=False,cancel_futures=True)
