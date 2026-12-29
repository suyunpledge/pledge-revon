"""Read user-selected data from one checked handle. Budgets bound decoded work, not file size."""
from contextlib import contextmanager
import codecs
import io
import os
from pathlib import Path
import stat
import tempfile
import zipfile

from revon.secrets import assert_public_path

MiB = 1024 * 1024
WORD = frozenset({'.docx', '.docm', '.dotx', '.dotm'})
SHEET = frozenset({'.xlsx', '.xlsm', '.xltx', '.xltm'})
DECK = frozenset({'.pptx', '.pptm', '.ppsx', '.ppsm', '.potx'})
STRUCTURED = WORD | SHEET | DECK | {'.pdf', '.odt', '.odp', '.ods', '.csv', '.tsv', '.rtf'}
LEGACY = {'.doc': '.docx', '.xls': '.xlsx', '.ppt': '.pptx'}


class EditorCapacity(ValueError):
    """Valid data that needs local paging instead of a live editable DOM."""


def check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError('已取消文件解析。')


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


@contextmanager
def source(path, *, root=None):
    path = Path(path).resolve(strict=True)
    assert_public_path(path)
    def opener(name, flags):
        return os.open(name, flags | getattr(os, 'O_NONBLOCK', 0))
    with open(path, 'rb', opener=opener) as handle:
        st = os.fstat(handle.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ValueError('请选择普通文件。')
        assert_public_path(path, opened=st)
        if root is not None and not path.is_relative_to(Path(root).resolve(strict=True)):
            raise PermissionError('文件不在允许的目录中。')
        if not os.path.samestat(st, path.stat()):
            raise PermissionError('打开的文件已被替换，请重新选择。')
        yield handle
        if _stamp(st) != _stamp(os.fstat(handle.fileno())) or not os.path.samestat(st, path.stat()):
            raise ValueError('文件在读取期间被修改，请保存后重新添加。')


def encoding(stream, cancel=None):
    """Check UTF-8 in chunks before falling back to the common Chinese Windows encoding."""
    stream.seek(0)
    prefix = stream.read(8192)
    stream.seek(0)
    if prefix.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return 'utf-32'
    if prefix.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return 'utf-16'
    if prefix.startswith(codecs.BOM_UTF8):
        return 'utf-8-sig'
    if b'\x00' in prefix or prefix.startswith((b'PK\x03\x04', b'\xd0\xcf\x11\xe0', b'%PDF-', b'MZ\x90')):
        raise ValueError('此文件不是可读取的文本。请保留正确的文件扩展名。')
    decoder = codecs.getincrementaldecoder('utf-8')()
    try:
        while chunk := stream.read(256 * 1024):
            check_cancel(cancel)
            decoder.decode(chunk)
        decoder.decode(b'', final=True)
        return 'utf-8'
    except UnicodeDecodeError:
        return 'gb18030'
    finally:
        stream.seek(0)


@contextmanager
def text_stream(stream, cancel=None):
    wrapped = io.TextIOWrapper(stream, encoding=encoding(stream, cancel), newline='')
    try:
        yield wrapped
    except UnicodeError:
        raise ValueError('文件编码无法识别。支持 UTF-8、带字节序标记的 UTF-16/32 和 GB18030。') from None
    finally:
        wrapped.detach()


class OfficePackage:
    """Permit local ZIP parts only. Do not decompress arbitrary media or fetch relationships."""

    def __init__(self, archive, cancel):
        self.zip, self.cancel = archive, cancel
        self.names = set()
        self.remaining = 512 * MiB
        for part in archive.infolist():
            name = part.filename
            if (name.startswith('/') or '\\' in name or ':' in name or '..' in name.split('/')
                    or name in self.names or name != part.orig_filename):
                raise ValueError('办公包内含无效的路径或重复的内容项。')
            if part.flag_bits & 1:
                raise ValueError('请先将加密文件另存为未加密副本。')
            self.names.add(name)

    def chunks(self, name, *, limit=256*MiB):
        """Stream selected XML. No DTD, XML entities, executable parts or external access."""
        check_cancel(self.cancel)
        if name not in self.names:
            raise ValueError('办公文件缺少必要的内容项。')
        if self.zip.getinfo(name).file_size > min(limit, self.remaining):
            raise ValueError('所选文档的结构数据展开量过大，请按章节或工作表拆分。')
        tail = b''
        with self.zip.open(name) as raw:
            while data := raw.read(128 * 1024):
                check_cancel(self.cancel)
                limit -= len(data)
                self.remaining -= len(data)
                if min(limit, self.remaining) < 0:
                    raise ValueError('办公结构数据超过安全解析容量。')
                probe = (tail + data).replace(b'\0', b'').upper()
                if b'<!DOCTYPE' in probe or b'<!ENTITY' in probe:
                    raise ValueError('不支持含外部声明或实体的 XML 文件。')
                tail = probe[-24:]
                yield data

    def blob(self, name, *, limit=4*MiB):
        return b''.join(self.chunks(name, limit=limit))

    def iterxml(self, name, tags, *, nested=()):
        """Yield one complete record at a time and release its preceding siblings."""
        from lxml import etree as ET
        parser = ET.XMLPullParser(events=('end',), tag=tags, resolve_entities=False,
                                  load_dtd=False, no_network=True, recover=False, huge_tree=False)
        for data in self.chunks(name):
            parser.feed(data)
            for _, node in parser.read_events():
                if nested and any(parent.tag.rsplit('}', 1)[-1] in nested for parent in node.iterancestors()):
                    continue
                yield node
                node.clear()
                parent = node.getparent()
                if parent is not None:
                    while node.getprevious() is not None:
                        del parent[0]
        parser.close()

    def xml(self, name, *, limit=4*MiB):
        from lxml import etree as ET
        return ET.fromstring(self.blob(name, limit=limit), ET.XMLParser(
            resolve_entities=False, load_dtd=False, no_network=True, recover=False, huge_tree=False))

    @contextmanager
    def interchange(self, prefix):
        """Bound the XML copy given to python-pptx/openpyxl. Neither needs embedded media."""
        with tempfile.SpooledTemporaryFile(max_size=3*MiB) as out:
            with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_STORED) as filtered:
                for name in sorted(self.names):
                    if name not in ('[Content_Types].xml', '_rels/.rels') and not (
                        name.startswith(prefix + '/') and name.lower().endswith(('.xml', '.rels'))
                        and not name.startswith((prefix+'/embeddings/', prefix+'/media/', prefix+'/activeX/'))):
                        continue
                    if name == '[Content_Types].xml' and prefix == 'ppt':
                        # Presentation accepts the same slide structure from template/slideshow variants.
                        from lxml import etree as ET
                        content = self.xml(name)
                        for item in content:
                            if item.get('PartName') == '/ppt/presentation.xml':
                                item.set('ContentType', 'application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml')
                        filtered.writestr(name, ET.tostring(content, encoding='UTF-8'))
                        continue
                    with filtered.open(name, 'w') as dst:
                        ceiling = 96*MiB if name.startswith('xl/worksheets/') else 16*MiB
                        for data in self.chunks(name, limit=ceiling):
                            dst.write(data)
            out.seek(0)
            yield out


@contextmanager
def package(stream, cancel=None):
    try:
        stream.seek(0)
        if stream.read(8).startswith(b'\xd0\xcf\x11\xe0'):
            raise ValueError('文件已加密或采用旧版 Office 格式。请另存为未加密的新版文件。')
        # Check the central directory (including ZIP64) before ZipFile materializes it.
        end = zipfile._EndRecData(stream)
        if not end:
            raise ValueError('文件并非有效的办公包，请检查格式或重新下载。')
        if end[zipfile._ECD_ENTRIES_TOTAL] > 32000 or end[zipfile._ECD_SIZE] > 12*MiB:
            raise ValueError('办公包的内部目录过大。')
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            yield OfficePackage(archive, cancel)
    except (zipfile.BadZipFile, EOFError, SyntaxError) as exc:
        raise ValueError('办公文件损坏，无法完整解析。请另存一份副本后再试。') from exc


@contextmanager
def pdf_document(stream):
    from PySide6.QtCore import QFile, QIODevice
    from PySide6.QtPdf import QPdfDocument
    # Random access to the same checked descriptor, without a full-file QBuffer.
    device = QFile()
    if not device.open(stream.fileno(), QIODevice.OpenModeFlag.ReadOnly):
        raise ValueError('无法打开 PDF。')
    pdf = QPdfDocument()
    try:
        pdf.load(device)
        if pdf.error() == QPdfDocument.Error.IncorrectPassword:
            raise ValueError('请先解密 PDF。')
        if pdf.pageCount() < 1:
            raise ValueError('无法读取 PDF，请检查文件是否完整或已加密。')
        yield pdf
    finally:
        pdf.close()
        device.close()


class PendingFile:
    """Delete abandoned drafts. Sent files are moved atomically into the local attachment store."""

    def __init__(self, folder, category):
        from .local_tool_runtime import workspace_path
        root = Path(folder)
        root.mkdir(parents=True, exist_ok=True)
        parent = workspace_path(root, category)
        parent.mkdir(exist_ok=True)
        self.temp = tempfile.NamedTemporaryFile(dir=parent, suffix='.partial', delete=False)
        self.path = Path(self.temp.name)
        self.root = root.resolve()

    def publish(self, folder, dest):
        if self.root != Path(folder).resolve():
            raise ValueError('附件属于其他会话存储，请重新选择。')
        if self.path != dest and self.path is not None:
            self.temp.close()
            os.replace(self.path, dest)
            self.path = None
        if not dest.is_file():
            raise ValueError('长附件快照不可用，请重新添加。')

    def discard(self):
        if getattr(self, 'path', None) is not None:
            self.temp.close()
            self.path.unlink(missing_ok=True)
            self.path = None

    def __del__(self):
        try:
            self.discard()
        except OSError:
            pass
