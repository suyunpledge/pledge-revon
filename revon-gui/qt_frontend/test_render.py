"""Local reply-rendering contracts. Exercises the installed Qt version without network access."""
import json, unittest, tempfile, base64, sys
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtCore import QUrl
from qt_frontend import rich_view as view
from qt_frontend._test_app import APP
from qt_frontend.controller import ChatController

class RendererTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.r=view.RichRenderer(None,self.root)

    def test_fences_math_tables_and_plain(self):
        for text in ['# H','**标题**','[a](https://example.org)','a | b\n---|---\n1 | 2',
                     r'\[x^2\]',r'用 $E=mc^2$ 表示','<html>...</html>','<svg></svg>',
                     'https://example.org/']:
            self.assertTrue(self.r.rich(text),text)
        for k in ['mermaid','html','css','js','javascript','math','latex','katex','echarts','three','card','whiteboard',
                  'canvas','svg','monaco','pdf','audio','video','live2d','spine','matter','game','webgl','leaflet','geojson']:
            self.assertTrue(self.r.rich(chr(96)*3+k+'\n{}\n'+chr(96)*3))
        for t in ('','一条普通消息','1 + 2 = 3','*'*(view.MAX_MESSAGE+1)):
            self.assertFalse(self.r.rich(t))
        self.assertIsNone(self.r._profile)

    def test_local_resource_origins_and_paths(self):
        self.assertEqual(view.asset_path(QUrl(view.HOME)),view.ROOT/'index.html')
        self.assertEqual(view.asset_path(QUrl('revonview://play/frame.html')),view.ROOT/'frame.html')
        self.assertTrue(view.asset_path(QUrl('revonview://ui/aurora.png')).is_file())
        for u in ('revonview://ui/frame.html','revonview://play/main.js','file:///c:/anything.js','revonview://unknown/index.html',
                  'revonview://ui/../secret.js','revonview://ui/%2e%2e/a.js','revonview://ui/missing.py','revonview://ui/..%5Ctest.js'):
            self.assertIsNone(view.asset_path(QUrl(u)),u)

    def test_no_network_no_local_file_access(self):
        t=view.QWebEngineUrlRequestInfo.ResourceType
        for u,kind,ok in [(view.HOME,t.ResourceTypeMainFrame,True),('revonview://play/frame.html',t.ResourceTypeSubFrame,True),
            ('revonview://ui/index.html',t.ResourceTypeSubFrame,False),('revonview://ui/vendor/md.js',t.ResourceTypeScript,True),
            ('file:///c:/notes.txt',t.ResourceTypeXhr,False),('https://example.org',t.ResourceTypeMainFrame,False),
            ('https://example.org/img.png',t.ResourceTypeImage,False),('http://127.0.0.1/',t.ResourceTypeXhr,False),
            ('revonview://ui/file/abc',t.ResourceTypeScript,False),('revonview://ui/file/abc',t.ResourceTypeXhr,True)]:
            seen=[]
            request=SimpleNamespace(requestUrl=lambda:QUrl(u),resourceType=lambda:kind,
                                    requestMethod=lambda:b'GET',block=seen.append)
            self.r.boundary.interceptRequest(request)
            self.assertEqual(not seen,ok,u)

    def test_import_tokens_and_release(self):
        p=self.root/'test.html'
        p.write_text('<p>Hello</p>',encoding='utf8')
        row=self.r.importLocal(QUrl.fromLocalFile(str(p)))
        second=self.r.importLocal(QUrl.fromLocalFile(str(p)))
        self.assertNotEqual(second['token'],row['token'])
        self.assertNotIn(str(p),json.dumps(row))
        self.assertEqual(second['key'],row['key'])
        self.assertEqual(bytes(self.r.assets.files[row['token']]),p.read_bytes())
        self.r.release(row['token'])
        self.assertNotIn(row['token'],self.r.assets.files)
        self.assertIn('error',self.r.importLocal(QUrl('https://example.org/doc.pdf')))
        self.assertIn('error',self.r.importLocal(QUrl('file://remote/dir/notes.html')))

    def test_annotations_scope_and_durability(self):
        key=self.r.stateKey('test','message')
        self.assertNotEqual(key,self.r.stateKey('other','message'))
        self.assertTrue(self.r.remember(key,'{"p":2}',True))
        self.assertEqual(self.r.recall(key),'{"p":2}')
        other=view.RichRenderer(None,self.root)
        self.assertEqual(other.recall(key),'{"p":2}')
        self.assertFalse(other.remember('../file','{}',True))
        self.assertFalse(other.remember(key,'[]',True))
        self.assertFalse(other.remember(key,'invalid',True))
        other.remember(key,'{"p":3}',False)
        self.assertEqual(view.RichRenderer(None,self.root).recall(key),'{"p":2}')

    def test_export_destination_and_file_types(self):
        url=lambda ext:QUrl.fromLocalFile(str(self.root/('out.'+ext)))
        self.assertTrue(self.r.saveCopy(url('txt'),'中文 ✓','text/plain'))
        self.assertEqual((self.root/'out.txt').read_text('utf8'),'中文 ✓')
        self.assertFalse(self.r.saveCopy(url('exe'),'other','text/plain'))
        self.assertFalse(self.r.saveCopy(url('png'),'bad!','image/png'))
        self.assertTrue(self.r.saveCopy(url('png'),base64.b64encode(b'\x89PNG\r\n\x1a\nQA').decode(),'image/png'))

    def test_gallery_assets_are_local(self):
        for name in ['vendor/md.js','vendor/katex.min.js','vendor/mermaid.js','vendor/echarts.js','vendor/schema.mjs','vendor/three.mjs',
                     'vendor/monaco.mjs','vendor/pdf.min.mjs','vendor/leaflet.js','vendor/matter.js','vendor/skeleton.js','vendor/cubism4.js',
                     'vendor/world.json','index.html','frame.html','demo.pdf','demo.webm','actors.js']:
            self.assertTrue((view.ROOT/name).is_file(),name)
        self.assertFalse(list(view.ROOT.rglob('*live2dcubismcore*')))
        frame=(view.ROOT/'frame.html').read_text('utf-8')
        self.assertIn("connect-src blob: data:",frame)
        self.assertNotIn('allow-same-origin',(view.ROOT/'kit.js').read_text('utf-8'))
        self.assertNotIn('qt.webChannelTransport',frame)

    def test_preview_paths_only_from_chosen_files(self):
        c=ChatController(self.root)
        try:
            msg=SimpleNamespace(attachment_names=('local.pdf',),work_pngs={})
            self.assertNotIn('previewUrl',c._sent_cards(msg)[0])
            self.assertIn('previewUrl',c._sent_cards(msg,[{'path':str(self.root/'local.pdf')}])[0])
            self.assertNotIn('previewUrl',c._sent_cards(msg,[{'path':str(self.root/'other.pdf')}])[0])
        finally:
            c.shutdown()
            c.deleteLater()
            APP.processEvents()
