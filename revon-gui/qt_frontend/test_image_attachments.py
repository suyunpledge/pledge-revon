"""Images survive a saved turn and the native model receives a bounded visual input."""
from io import BytesIO
import json
from pathlib import Path
import struct
import tempfile
from threading import Event
import unittest

import numpy as np
from PIL import Image,ImageDraw
from PySide6.QtCore import QUrl
from revon.model3d import decode,analyze, encode,compile_spec
from revon.model3d.render import contact_sheet
from revon.policy import Mode, Policy, Sandbox
from revon.tools import ToolContext, build_builtin_registry
from . import test_backend, visual_tools, work_png
from .model_recipes import ModelRecipes


class ImageAttachmentTests(unittest.TestCase):
    setUp = test_backend.BackendTests.setUp
    tearDown = test_backend.BackendTests.tearDown

    def test_jpeg_and_large_png_local_receipts_and_native_pixels(self):
        c=self.controller
        files=[self.home/'reference.png',self.home/'side.jpg']
        Image.fromarray(np.random.default_rng(15).integers(0,256,(1024,1024,3),dtype='uint8')).save(files[0])
        Image.new('RGB',(384,256),'red').save(files[1])
        self.assertGreater(files[0].stat().st_size,2*1024*1024)
        def tools():
            return visual_tools.tools({'model':'fixture','routeCapabilities':{'vision':True}},chat=True), dispatch
        def dispatch(target,a,cancel):
            return visual_tools.call(target,a,None,c.store.folder,cancel,chat=True,
                                     uploads=work_png.session_refs(c._history))
        c.chat_mcp_tools=tools
        c.setConversationMode('chat')
        c.tool_authorizer=lambda:lambda *_:None
        c.addAttachmentUrls([QUrl.fromLocalFile(str(f)) for f in files])
        self.assertEqual(c.attachments,[f.name for f in files])
        self.assertTrue(all(card['image'] and card['status']=='待发送' for card in c.attachmentPreviews))
        c.send()
        test_backend.until(lambda:not c.busy)
        sent=[r for r in c.messages.rows if r['roleName']=='user'][0]['messageAttachments']
        self.assertEqual([card['status'] for card in sent],['已附加','已附加'])
        for card,f in zip(sent,files):
            self.assertEqual(work_png.snapshot_path(c.store.folder,card['ref']).read_bytes(),f.read_bytes())
        requests=test_backend.Gateway.requests
        imgs=[p for req in requests for m in req['messages'] if isinstance(m['content'],list) for p in m['content'] if p.get('type')=='image_url']
        self.assertEqual(len(imgs),2)
        self.assertTrue(all(len(p['image_url']['url']) < 2_900_000 for p in imgs))
        sid=c._sid
        c.newSession()
        c.selectSession(sid)
        self.assertEqual(c.messages.rows[0]['messageAttachments'],sent)
        f=next(p for p in (c.store.folder/'sessions').glob('*.json'))
        self.assertNotIn('data:image',f.read_text('utf8'))
        self.assertFalse(visual_tools.call(('visual','view_image'),{'path':sent[0]['ref']},None,c.store.folder,
                                           Event(),chat=True,uploads={})['ok'])


class OrganicExportTests(unittest.TestCase):
    def test_three_colored_layers_and_sweep_export(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        path=folder/'figure.png'
        im=Image.new('RGB',(400,400),'#282836')
        draw=ImageDraw.Draw(im)
        outlines=[[[30,240],[42,115],[165,200],[165,302],[84,270]],
                  [[230,180],[308,52],[359,174],[341,292],[225,302]],
                  [[150,132],[200,115],[267,130],[290,240],[256,338],[158,338],[117,250]]]
        layers=[]
        for i,(name,outline,color,position) in enumerate(zip(('wing.left','wing.right','body'),outlines,
                                                              ('#dbb8ee','#d0a0d0','#f7efdf'),(-23,-20,0))):
            draw.polygon([tuple(p) for p in outline],fill=color)
            layers.append(dict(name=name,outline=outline,offset_mm=position,thickness_mm=2,depth_mm=4+i))
        im.save(path)
        inp=work_png.select(path)
        _,refs=work_png.publish(folder,[inp])
        target=('visual','model3d_trace_layers')
        payload=dict(path=inp['work_png'],height_mm=150,layers=layers)
        measured=visual_tools.call(target,payload,folder,folder,Event(),uploads=refs)
        self.assertTrue(measured['ok'],measured)
        ledger=ModelRecipes()
        brief=json.loads(ledger.remember(measured)['content'])
        self.assertGreater(brief['projection_iou'],.98)
        with self.assertRaises(ValueError):
            ModelRecipes().expand(dict(spec=brief['spec']))
        effective=ledger.expand(dict(spec=brief['spec']))
        mesh,info=compile_spec(effective['spec'])
        glb=encode(mesh,'glb',front=info['front_surface'])
        size=struct.unpack_from('<I',glb,12)[0]
        doc=json.loads(glb[20:20+size])
        self.assertIn('COLOR_0', doc['meshes'][0]['primitives'][0]['attributes'])
        report=analyze(decode(glb,'glb'),units='mm',purpose='visual',expect=effective['expect'])
        self.assertTrue(report['passed'],report)
        self.assertEqual(report['shells'],len(brief['layers']))
        self.assertGreaterEqual(report['shells'],3)
        self.assertEqual(doc['images'][0]['mimeType'],'image/jpeg')
        self.assertIn('TEXCOORD_0',doc['meshes'][0]['primitives'][-1]['attributes'])
        with Image.open(BytesIO(contact_sheet(mesh,128,front=info['front_surface']))) as preview:
            front = preview.crop((130,1,258,129))
            r,g,b = np.array(front,dtype='int16').transpose(2,0,1)
            self.assertTrue(((r > g+10) & (b > g+10)).any())
        ctx = ToolContext(Policy(workspace=folder,mode=Mode.ACCEPT_EDITS,sandbox=Sandbox.WORKSPACE_WRITE,
                                 non_interactive=True),folder)
        self.addCleanup(ctx.secret_scope.close)
        expect = dict(effective['expect'],max_size=[None,None,150],through_holes=0)
        extra_check = dict(effective,path='figure.glb',purpose='visual',expect=expect)
        saved = build_builtin_registry().invoke('model3d_build', extra_check, ctx)
        self.assertTrue(saved.ok,saved.error)
        ledger.record(extra_check,dict(ok=True,meta=saved.meta))
        self.assertEqual(ledger.proof[1],'figure.glb')
        self.assertTrue(saved.meta['files'][0]['reread_checks_passed'])
        sweep,_=compile_spec(dict(model=dict(op='sweep',points=[[0,0,0],[0,2,5],[1,3,8],[2,6,10]],
                                            radii=[2,1.5,.8,.25])))
        self.assertTrue(analyze(sweep,units='mm',purpose='visual')['passed'])
        self.assertFalse(visual_tools.call(target,payload,folder,folder,Event(),uploads={})['ok'])

    def test_foreground_extends_rough_outline_and_embeds_small_features(self):
        import cv2
        from revon.model3d.visfunc_layers import measure

        color = '#f4d4eb'
        background = (28,90,115)
        art = Image.new('RGB',(320,320),background)
        draw = ImageDraw.Draw(art)
        draw.polygon([(100,41),(124,80),(196,80),(225,35),(219,122),(253,262),
                      (188,282),(145,270),(92,289),(67,261),(104,122)],fill=color)
        draw.ellipse((125,110,139,124),fill='#d51040')
        draw.ellipse((175,110,189,124),fill='#d51040')
        draw.line([(116,193),(124,211),(113,240)],fill='#64238f',width=5)
        drawing = BytesIO()
        art.save(drawing,'PNG')
        rough = [[104,70],[210,70],[219,120],[239,252],[188,269],[145,257],
                 [92,275],[82,245],[105,113]]
        result = measure(drawing.getvalue(),dict(height_mm=150,layers=[
            dict(name='figure',outline=rough,offset_mm=0,thickness_mm=8,depth_mm=5)]),Event())
        self.assertEqual(result['silhouette_method'],'pixels')
        self.assertGreater(result['projection_iou'], result['seed_iou'])
        mesh, meta = compile_spec(result['spec'])
        glb = encode(mesh,'glb',front=meta['front_surface'])
        body = decode(glb,'glb')
        origin_x, origin_y = result['source_mapping']
        pitch = result['mm_per_pixel']
        vertices = np.rint([(origin_x+x/pitch,origin_y-z/pitch) for x,_,z in body.vertices]).astype('int32')
        projection = np.zeros((320,320),'uint8')
        for triangle in body.triangles:
            cv2.fillConvexPoly(projection,vertices[list(triangle)],1)
        expected = np.any(np.asarray(art) != background,axis=2)
        self.assertGreater((projection & expected).sum()/(projection | expected).sum(),.93)
        self.assertTrue(analyze(body,expect=result['expect'],purpose='visual')['passed'])
        json_bytes = struct.unpack_from('<I',glb,12)[0]
        doc = json.loads(glb[20:20+json_bytes])
        image_view = doc['bufferViews'][doc['images'][0]['bufferView']]
        start = 28+json_bytes+image_view['byteOffset']
        with Image.open(BytesIO(glb[start:start+image_view['byteLength']])) as image:
            pixels = np.array(image,dtype='int16')
            r,g,b = pixels.transpose(2,0,1)
            self.assertGreater(((r>150)&(r-g>70)&(r-b>35)).sum(),80)
            self.assertGreater(((b-r>20)&(r-g>25)&(g<80)).sum(),40)
