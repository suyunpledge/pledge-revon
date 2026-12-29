"""A single short-lived, workspace-scoped text reader for oversized Office imports."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from uuid import uuid4

from .attachment_text import call, prepare
from revon.secrets import SecretScope


class ImportReader:
    """Only the native picker can create a preview. Page requests never accept paths."""

    def __init__(self):
        self.temp = self.item = self.owner = self.ticket = None
        self.closed = Event()

    def close(self):
        temp, self.temp = self.temp, None
        self.item = self.owner = self.ticket = None
        if temp is not None:
            temp.cleanup()

    def open(self, root, path):
        self.close()
        temp = TemporaryDirectory(prefix='revon-read-')
        scope = SecretScope()
        try:
            item = prepare(path, secret_scope=scope, folder=temp.name, cancel=self.closed)
            ref = item.get('document_ref')
            if ref:
                from .attachment_text import for_prompt
                for_prompt(temp.name, item)
            self.temp = temp
            self.item = item
            self.owner = Path(root).resolve()
            self.ticket = uuid4().hex
            return {'reader': self.ticket, 'title': path.name, 'pages': item['pages'],
                    'chars': item['chars'], 'size': item['file_size']}
        except Exception:
            temp.cleanup()
            raise
        finally:
            scope.close()

    def request(self, root, args):
        try:
            if (not self.ticket or args.get('reader') != self.ticket or
                    self.owner != Path(root).resolve() or self.closed.is_set()):
                raise ValueError('只读预览已关闭，请重新选择文件。')
            if args['action'] == 'closeReader':
                self.close()
                data = True
            else:
                ref = self.item.get('document_ref')
                if not ref:
                    data = dict(page=1, pages=1, text=self.item['content'])
                else:
                    answer = call(self.temp.name, {ref}, dict(path=ref, page=args.get('page',1),
                                  query=args.get('query','')), self.closed)
                    if not answer['ok']:
                        raise ValueError(answer['content'])
                    data = {'text': answer['content'], **answer['meta']}
            return json.dumps({'ok':True,'data':data}, ensure_ascii=False)
        except (OSError, ValueError, KeyError) as exc:
            return json.dumps({'ok':False,'error':str(exc)}, ensure_ascii=False)
