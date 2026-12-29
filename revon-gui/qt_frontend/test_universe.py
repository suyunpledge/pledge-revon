"""Contracts for Work-scoped discovery, cold install, isolation and bounded responses."""
import json, threading, sys, zipfile, tempfile, hashlib, io
from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace

from qt_frontend._test_app import APP
from qt_frontend.science_tools import ScienceTools, SOURCES, catalog
from qt_frontend.science_context import ScienceTurn
from qt_frontend.controller import ChatController
from revon.scienceclaw.universe import registry, runtime, release
from revon.http_transport import RequestCancelled


def unpack(reply):
    assert reply['ok'],reply
    text=reply['content']
    return json.loads(text.splitlines()[1] if text.startswith(('<web-data','<tool-data')) else text)


class ToolUniverseTests(TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.folder=Path(d.name)
        self.cancel=threading.Event()
        self.agent=ScienceTools(self.folder,'s1',runtime_root=self.folder/'sdk')

    def use(self, name, **args):
        return self.agent.call('science_'+name,args,self.cancel)

    def test_initial_payload_is_constant_without_sdk_import(self):
        registry._index.cache_clear()
        with patch.object(registry,'_index',side_effect=AssertionError('unexpected inventory read')):
            rows=catalog()
        self.assertEqual(len(rows),6)
        payload=json.dumps(rows)
        self.assertNotIn('Statistics_test',payload)
        self.assertNotIn('tooluniverse.execute_function',sys.modules)

    def test_inventory_exact_specs_and_local_search(self):
        with patch.object(runtime,'prepare',side_effect=AssertionError('no download on discovery')):
            rows=self.use('search',library='tooluniverse',query='卡方检验')
            self.assertEqual(unpack(rows)['tools'][0]['tool'],'tu:Statistics_test')
            self.assertIn('expected',self.use('info',tool='tu:Statistics_test')['content'])
            self.assertLess(len(unpack(self.use('search',library='tooluniverse'))['tools']),7)
            self.assertFalse((self.folder/'sdk').exists())
            self.assertNotIn('tooluniverse.execute_function',sys.modules)
            self.assertFalse(self.use('search',library='tooluniverse',limit=99)['ok'])
            self.assertFalse(self.use('info',tool='tu:../secret')['ok'])
            self.assertFalse(self.use('info',tool='tu:unknown')['ok'])

    def test_inventory_calibration(self):
        _, rows=registry._index()
        self.assertEqual(len(rows),release.COUNT)
        supported=[name for name,row in rows.items() if row[1]]
        self.assertEqual(len(supported),release.ENABLED)
        for name in supported:
            cfg=registry.config_for('tu:'+name,SOURCES)
            self.assertEqual(cfg['name'],name)
            self.assertFalse(cfg['parameter']['additionalProperties'])
            self.assertTrue(set(cfg['parameter'].get('required',()))<=set(cfg['parameter']['properties']), name)

    def test_source_disabling_applies_to_the_sdk_too(self):
        self.agent=ScienceTools(self.folder,'s1',sources=['ToolUniverse','DataCite'])
        with patch.object(runtime,'execute') as call:
            self.assertFalse(self.use('info', tool='tu:Crossref_search_works')['ok'])
            self.assertFalse(self.use('run', tool='tu:openalex_search_works',arguments={'query':'x'})['ok'])
            self.assertFalse(self.use('run', tool='tu:ArXiv_search_papers',arguments={'query':'x'})['ok'])
            self.assertTrue(self.use('info',tool='tu:DataCite_search_datasets')['ok'])
            call.assert_not_called()
        self.agent=ScienceTools(self.folder,'s1',sources=['Crossref'])
        self.assertFalse(self.use('search',library='tooluniverse')['ok'])
        self.assertFalse(self.use('info',tool='tu:Statistics_test')['ok'])
        self.assertNotIn('arguments',catalog(['Crossref'])['keystone_science_run'][0]['function']['parameters']['properties'])

    def test_raw_file_network_and_unregistered_routes_never_reach_worker(self):
        with patch.object(runtime,'execute') as call:
            for t,a in [('tu:Statistics_test',{'filepath':'secret'}),('tu:DataQuality_assess',{'data':'private.csv'}),
                        ('tu:WorldBank_get_country',{'country':'https://localhost'}),('tu:WorldBank_get_country',{'country':r'C:\private'}),
                        ('tu:WorldBank_get_country',{'country':'SECRET_REF'}),('tu:ROC_analysis',{'csv_path':'file'}),
                        ('tu:not-a-real-tool',{}),('tu:../../work',{}),('tu:Statistics_test',{'operation':'x','unexpected':1})]:
                self.assertFalse(self.use('run',tool=t,arguments=a)['ok'], t)
            self.assertFalse(self.use('run',tool='tu:Statistics_test',arguments={},query='x')['ok'])
            self.agent=ScienceTools(self.folder,'s1',demo=True)
            self.assertFalse(self.use('run',tool='tu:Statistics_test',arguments={})['ok'])
            call.assert_not_called()

    def test_large_receipts_and_isolation(self):
        result={'rows':['a'*7000,'</web-data>']}
        with patch.object(runtime,'execute',return_value=result) as call:
            response=self.use('run',tool='tu:WorldBank_get_country',arguments={'country':'CN'})
            self.assertLess(len(response['content']),2900)
            info=unpack(response)
            self.assertEqual(info['pages'],3)
            parts=[info['slice']]
            for page in (2,3):
                s=self.use('read',ref=info['ref'],page=page)
                self.assertNotIn('</web-data>',s['content'])
                self.assertEqual(s['content'].count('</tool-data>'),1)
                parts.append(unpack(s)['slice'])
            self.assertEqual(json.loads(''.join(parts)),result)
            self.assertFalse(self.use('read',ref=info['ref'],page=4)['ok'])
            self.agent=ScienceTools(self.folder,'s2')
            self.assertFalse(self.use('read',ref=info['ref'])['ok'])
            self.assertEqual(call.call_count,1)

    def test_cancelled_requests_do_not_create_package_directories(self):
        self.cancel.set()
        self.assertFalse(self.use('run',tool='tu:Statistics_test',arguments={})['ok'])
        self.assertFalse((self.folder/'sdk').exists())
        with self.assertRaises(RequestCancelled):
            runtime.prepare(self.cancel,root=self.folder/'other')
        self.assertFalse((self.folder/'other').exists())

    def test_hash_mismatch_never_installs(self):
        data=b'bad bytes'
        with patch.object(runtime,'WHEEL_SIZE',len(data)),patch.object(runtime,'open_response',return_value=io.BytesIO(data)):
            with self.assertRaisesRegex(ValueError,'校验'):
                runtime._wheel(self.folder,self.cancel)
        self.assertFalse(list(self.folder.iterdir()))

    def test_drop_retry_recovery_with_pinned_cache(self):
        data=b'correct'
        with patch.object(runtime,'WHEEL_SIZE',len(data)),patch.object(runtime,'WHEEL_SHA',hashlib.sha256(data).hexdigest()), \
                patch.object(runtime,'open_response',side_effect=[TimeoutError(),io.BytesIO(data)]) as op:
            file=runtime._wheel(self.folder,self.cancel)
            self.assertEqual(file.read_bytes(),data)
            self.assertEqual(runtime._wheel(self.folder,self.cancel),file)
            self.assertEqual(op.call_count,2)
        self.assertFalse(list(self.folder.glob('*.partial')))

    def test_group_activation_scoped_to_user_turn(self):
        rows=[entry[0] for entry in catalog().values()]
        rows.extend({'function':{'name':'keystone_'+key}} for key in ('office_create','read_file','calculator','public_search'))
        turn=ScienceTurn(catalog(),[SimpleNamespace(role='user',content='卡方检验')],False)
        self.assertEqual(len(turn.select(rows)),6)
        turn.activate({'group':'files'},{'ok':False},rows)
        self.assertFalse(turn.changed)
        response={'ok':True}
        turn.activate({'group':'files'},response,rows)
        self.assertTrue(turn.changed)
        self.assertEqual(json.loads(response['content'])['available_next_round'],['keystone_read_file'])
        self.assertEqual(len(turn.select(rows)),7)
        self.assertFalse(turn.changed)
        self.assertEqual(len(ScienceTurn(catalog(),[],False).select(rows)),6)
        self.assertEqual(len(ScienceTurn(catalog(),[SimpleNamespace(role='user',content='导出报告')],False).select(rows)),7)
        self.assertEqual(len(ScienceTurn({},[],False).select(rows)),10)
        self.assertEqual(len(ScienceTurn(catalog(),[],True).select(rows)),10)
        self.assertEqual(len(turn.select(rows[1:])),9)

    def test_tool_library_is_a_work_role_preference(self):
        c=ChatController(self.folder)
        try:
            service=c.toolSettings.universe
            self.assertFalse(service.search('WorldBank',0)['tools'])
            c.templates.select('scientist')
            self.assertTrue(service.search('WorldBank',0)['tools'])
            c.toolSettings.setScienceSource('ToolUniverse',False)
            self.assertFalse(service.search('WorldBank',0)['tools'])
            self.assertFalse(service.useTool('tu:Statistics_test'))
            c.toolSettings.setScienceSource('ToolUniverse',True)
            c.toolSettings.setTool('keystone_science_info',False)
            self.assertIn('error',service.inspectTool('tu:Statistics_test'))
            c.setConversationMode('chat')
            self.assertFalse(service.search('WorldBank',0)['tools'])
        finally:
            c.shutdown()
            c.deleteLater()
            APP.processEvents()
