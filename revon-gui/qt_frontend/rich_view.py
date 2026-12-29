"""Private local origin for rich replies. No web channel or general filesystem access."""
from collections import OrderedDict
from pathlib import Path
import re
import secrets
import base64
import hashlib
import json

from PySide6.QtCore import QObject, Slot, Property, QByteArray, QFile, QIODevice, QUrl, QBuffer, QSaveFile
from PySide6.QtWebEngineCore import (QWebEngineUrlScheme, QWebEngineUrlSchemeHandler,
                                    QWebEngineUrlRequestInterceptor, QWebEngineUrlRequestJob,
                                    QWebEngineUrlRequestInfo)
from PySide6.QtWebEngineQuick import QQuickWebEngineProfile

ROOT = Path(__file__).resolve().parent/'rich'
SCHEME = 'revonview'
HOME = 'revonview://ui/index.html'
_TYPES = {'.html':'text/html','.js':'text/javascript','.mjs':'text/javascript','.css':'text/css',
          '.json':'application/json','.woff2':'font/woff2','.woff':'font/woff','.ttf':'font/ttf',
          '.png':'image/png','.jpg':'image/jpeg','.svg':'image/svg+xml','.wasm':'application/wasm',
          '.bcmap':'application/octet-stream','.pfb':'application/octet-stream','.icc':'application/octet-stream',
          '.bin':'application/octet-stream','.txt':'text/plain','.webm':'video/webm','.wav':'audio/wav','.pdf':'application/pdf'}
IMPORTS = set('md markdown txt html htm js css ts py cpp json svg xml geojson gltf glb obj stl zip pdf mp3 wav ogg flac m4a mp4 mov webm ogv m4v png jpeg jpg webp mmd mermaid tex'.split())
_RICH=re.compile(r'(?m)^[ \t]{0,3}(?:#{1,6} |>\s|\x60{3}|~~~|[*+-] |\d+[.)] |[-: ]{0,1024}\|[-:| ]{1,4096}$)'
                 r'|\[[^\]\n]{1,1200}\]\([^)]+\)|https?://|\*\*|__|~~|\x60[^\x60\n]+\x60|\$\$|\\[\[(]'
                 r'|\$[^\s$][^\n$]{0,800}\$|^[ \t]*<(?:!doctype html|html|body|main|section|canvas|style|div|svg)\b',re.I)
MAX_MESSAGE=1_500_000
MAX_FILE=160*1024*1024
_RICH_BLOCK=re.compile(r'(?:[\[\]<>$|]|\x60{3}|~~~|\\\(|https?://|^\s{0,3}#{1,6}\s)',re.I|re.M)


def register():
    if QWebEngineUrlScheme.schemeByName(b'revonview').name():
        return
    scheme=QWebEngineUrlScheme(b'revonview')
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    f=QWebEngineUrlScheme.Flag
    scheme.setFlags(f.SecureScheme | f.CorsEnabled | f.FetchApiAllowed)
    QWebEngineUrlScheme.registerScheme(scheme)


def local_path(url):
    if not url.isLocalFile() or url.host() or url.toLocalFile().startswith(('//','\\\\')):
        raise ValueError('请选择本机文件。')
    return Path(url.toLocalFile()).resolve(strict=False)


def asset_path(url):
    if url.scheme()!=SCHEME or url.userInfo() or url.port()!=-1:
        return None
    path=url.path()
    if url.host()=='play':
        return ROOT/'frame.html' if path=='/frame.html' else None
    if url.host()!='ui' or not re.fullmatch(r'/[a-zA-Z0-9_./@-]+',path) or '..' in path or '//' in path:
        return None
    if path=='/aurora.png':
        return ROOT.parent/'pets/aurora/reactions.png'
    p=(ROOT/path[1:]).resolve()
    if not p.is_relative_to(ROOT) or p.name=='frame.html' or p.suffix.lower() not in _TYPES:
        return None
    return p


class NetworkBoundary(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self,info):
        u=info.requestUrl()
        t=QWebEngineUrlRequestInfo.ResourceType
        kind=info.resourceType()
        allowed=False
        if kind==t.ResourceTypeMainFrame:
            allowed=u.toString().split('#')[0] in (HOME,'about:blank')
        elif kind==t.ResourceTypeSubFrame:
            allowed=u.toString() in ('revonview://play/frame.html','about:blank','about:srcdoc')
        elif u.scheme() in ('data','blob','about'):
            allowed=True
        elif u.scheme()==SCHEME and u.host()=='ui' and info.requestMethod()==b'GET':
            allowed=not u.path().startswith('/file/') or kind==t.ResourceTypeXhr
        if not allowed:
            info.block(True)


class Assets(QWebEngineUrlSchemeHandler):
    def __init__(self,parent):
        super().__init__(parent)
        self.files={}

    def requestStarted(self,job):
        url=job.requestUrl()
        deny=QWebEngineUrlRequestJob.Error.RequestDenied
        if job.requestMethod()!=b'GET' or url.scheme()!=SCHEME:
            job.fail(deny)
            return
        try:
            if url.host()=='ui' and url.path().startswith('/file/'):
                data=self.files.get(url.path()[6:])
                if data is None or job.initiator().host()!='ui':
                    job.fail(deny)
                    return
                device=QBuffer(job)
                device.setData(data)
                mime='application/octet-stream'
            else:
                p=asset_path(url)
                if p is None or not p.is_file():
                    job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
                    return
                device=QFile(str(p),job)
                mime=_TYPES[p.suffix.lower()]
            if not device.open(QIODevice.OpenModeFlag.ReadOnly):
                job.fail(deny)
                return
            job.reply(QByteArray(mime.encode('ascii')),device)
        except (ValueError,OSError,RuntimeError):
            job.fail(deny)


class RichRenderer(QObject):
    def __init__(self, parent, folder):
        super().__init__(parent)
        self.folder=Path(folder)/'renderer'
        self._profile=None
        self.assets=Assets(self)
        self.boundary=NetworkBoundary(self)
        self.states=OrderedDict()

    @Property(QObject, constant=True)
    def profile(self):
        if self._profile is None:
            p=QQuickWebEngineProfile(self)
            p.setOffTheRecord(True)
            p.setHttpCacheType(QQuickWebEngineProfile.HttpCacheType.MemoryHttpCache)
            p.setUrlRequestInterceptor(self.boundary)
            p.installUrlSchemeHandler(QByteArray(b'revonview'), self.assets)
            p.downloadRequested.connect(lambda r:r.cancel())
            self._profile=p
        return self._profile

    @Slot(str,result=bool)
    def rich(self,text):
        return bool(text and len(text)<=MAX_MESSAGE and _RICH.search(text))

    @Slot(str,bool,result=bool)
    @Slot(str,bool,bool,result=bool)
    def browserRequired(self,text,has_cards,receipt=False):
        # Native Markdown already handles simple prose, lists and bold runs. A web card
        # shouldn't create another Chromium view just for its one-line explanation.
        # A compact confirmation table beside a transfer receipt can also stay native.
        # Avoid spinning up and tearing down a WebEngineView on every session switch.
        if receipt and len(text)<=4000 and '|' in text and not _RICH_BLOCK.search(text.replace('|','')):
            rows=[line for line in text.splitlines() if '|' in line]
            if len(rows)<=20 and all(line.count('|')<=5 and len(line)<=72 for line in rows):
                return False
        return self.rich(text) and (not has_cards or len(text)>4000 or bool(_RICH_BLOCK.search(text)))

    @Slot(QUrl,result='QVariantMap')
    def importLocal(self,url):
        """Called only from a native user file selection. Messages never specify a path."""
        try:
            p=local_path(url)
            if p.suffix.lower()[1:] not in IMPORTS or not p.is_file() or p.stat().st_size>MAX_FILE:
                raise ValueError('格式不支持或文件超过 160 MB。')
            if p.suffix.lower() in ('.mp4','.m4v','.mov','.m4a'):
                return {'name':p.name,'native':QUrl.fromLocalFile(str(p)).toString()}
            if len(self.assets.files)>=4:
                raise ValueError('请先关闭其他文件预览。')
            with p.open('rb') as file:
                raw=file.read(MAX_FILE+1)
            if len(raw)>MAX_FILE:
                raise ValueError('文件过大，请选择小于 160 MB 的文件。')
            token=secrets.token_hex(24)
            self.assets.files[token]=QByteArray(raw)
            return {'name':p.name,'token':token,'kind':p.suffix.lower()[1:],
                    'key':hashlib.sha256(raw).hexdigest()}
        except (ValueError,OSError) as exc:
            return {'error':str(exc) if isinstance(exc,ValueError) else '无法打开本机文件。'}

    @Slot(str)
    def release(self,token):
        self.assets.files.pop(token,None)

    @Slot(QUrl,str,str,result=bool)
    def saveCopy(self,url,text,kind):
        # Save As is a native dialog. Content never supplies the destination.
        try:
            p=local_path(url)
            if p.suffix.lower() not in ('.txt','.md','.js','.html','.css','.py','.ts','.json','.svg','.png','.cpp'):
                return False
            if len(text)>3_000_000:return False
            if kind=='image/png':
                data=base64.b64decode(text,validate=True)
                if not data.startswith(b'\x89PNG\r\n\x1a\n') or p.suffix.lower()!='.png':return False
            else:
                data=text.encode('utf8')
            dest=QSaveFile(str(p))
            if not dest.open(QIODevice.OpenModeFlag.WriteOnly):return False
            return dest.write(data)==len(data) and dest.commit()
        except (OSError,ValueError):
            return False

    @Slot(str,str,result=str)
    def stateKey(self,session,txt):
        return hashlib.sha256((session+'\0'+txt).encode('utf-8',errors='replace')).hexdigest()

    @Slot(str,result=str)
    def recall(self,key):
        if not re.fullmatch('[0-9a-f]{64}',key):return '{}'
        if key in self.states:return self.states[key]
        try:
            p=self.folder/(key+'.json')
            if p.is_file() and not p.is_symlink() and p.stat().st_size<=2_500_000:
                content=p.read_text('utf8')
                if isinstance(json.loads(content),dict):return content
        except (OSError,ValueError,RecursionError):
            pass
        return '{}'

    @Slot(str,str,bool,result=bool)
    def remember(self,key,content,durable):
        if not re.fullmatch('[0-9a-f]{64}',key) or len(content)>1_500_000:return False
        try:
            if not isinstance(json.loads(content),dict):return False
            self.states[key]=content
            self.states.move_to_end(key)
            while len(self.states)>40:self.states.popitem(last=False)
            if not durable:return True
            data=content.encode('utf-8')
            if len(data)>2_500_000:return False
            self.folder.mkdir(exist_ok=True,parents=True)
            dest=QSaveFile(str(self.folder/(key+'.json')))
            if not dest.open(QIODevice.OpenModeFlag.WriteOnly):return False
            return dest.write(data)==len(data) and dest.commit()
        except (OSError,ValueError,RecursionError):
            return False
