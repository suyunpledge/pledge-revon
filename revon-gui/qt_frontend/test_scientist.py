import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from revon.agent_templates import get_template, known_tools, SCIENCE_TOOLS
from revon.scienceclaw import literature as lit
from qt_frontend import science_tools as tools
from qt_frontend._test_app import APP
from qt_frontend.controller import ChatController
from qt_frontend.conversation import turn_limit, tool_schemas
from qt_frontend.permissions import authorize
from qt_frontend.test_backend import Gateway, until
from http.server import ThreadingHTTPServer

def body(result):
    assert result['ok'], result
    raw=result['content']
    return json.loads(raw.splitlines()[1] if raw.startswith('<web-data') else raw)

def crossref(doi='10.1234/abc',year=2022,title='Light & heat',abstract='Summary'):
    return dict(DOI=doi,title=[title],author=[dict(given='Ann', family='Lee')],type='journal-article',
                published={'date-parts': [[year]]},abstract=abstract,**{'container-title':['Example']})

def openalex():
    return {'id':'https://openalex.org/W123','title':'Light & heat','doi':'https://doi.org/10.1234/ABC',
            'publication_year':2023,'type':'article','is_retracted':True,
            'abstract_inverted_index':{'light':[1],'Visible':[0]}}
def datacite():
    return {'attributes':{'doi':'10.1234/abc','titles':[{'title':'Sample dataset'}],'creators':[{'name':'Lab'}],
                          'publicationYear':2024, 'types':{'resourceTypeGeneral':'Dataset'},'version':'v1',
                          'rightsList':[{'rights':'CC BY'}]}}
def fetch(db,query,limit,lo,hi,exact,cancel):
    if db=='OpenAlex': data={'results':[openalex()]}
    elif db=='Crossref': data={'message':crossref() if exact else {'items':[crossref(),crossref('10.1234/def',year=1999)]}}
    elif db=='DataCite': data={'data':datacite() if exact else [datacite()]}
    else:
        return b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2311.00001v2</id><title>Test</title><author><name>Someone</name></author><published>2023-11-17</published><summary>Demo</summary></entry></feed>'
    return json.dumps(data).encode()

class Scientist(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.agent=tools.ScienceTools(self.root,'session-one')
        self.cancel=threading.Event()
        self.role=get_template('scientist')
        p=patch.object(lit,'_fetch',side_effect=fetch)
        self.fetch=p.start()
        self.addCleanup(p.stop)

    def controller(self,**kwargs):
        c=ChatController(self.root,**kwargs)
        def shutdown():
            c.shutdown()
            c.deleteLater()
            APP.processEvents()
        self.addCleanup(shutdown)
        return c

    def use(self,key,**args):
        return body(self.agent.call('science_'+key,args,self.cancel))

    def test_role_config(self):
        self.assertEqual(self.role.name,'科研助手')
        self.assertEqual(get_template('researcher').name,'信息调研师')
        self.assertEqual(set(tools.CATALOG),set(SCIENCE_TOOLS))
        self.assertTrue(set(self.role.expose) <= known_tools(),set(self.role.expose)-known_tools())
        self.assertTrue(set(self.role.prefer) <= set(self.role.expose))
        self.assertFalse(self.role.policy_warnings(),self.role.policy_warnings())
        self.assertEqual(turn_limit(self.root,self.role),36)
        (self.root/'revon.patch.json').write_text('[{"id":"loop","config":{"maxSteps":7}}]',encoding='utf8')
        self.assertEqual(turn_limit(self.root,self.role),7)

    def test_work_only_switch_persist_and_duplicate(self):
        c=self.controller()
        c._run_command('/role 科研助手')
        self.assertEqual(c.templates.activeId,'scientist')
        c.templates.useStarter(c.templates.activeStarters[0])
        self.assertIn('论文',c.draft)
        self.assertEqual(self.controller().templates.activeName,'科研助手')
        copy=c.templates.duplicate('scientist')
        c.templates.select(copy)
        self.assertTrue(c.toolSettings.snapshot()[1]('keystone_science_run'))
        c.setConversationMode('chat')
        c.templates.refresh()
        self.assertFalse(c.templates.activeId)
        self.assertNotIn(copy,[r['id'] for r in c.templates.rows])
        self.assertNotIn('scientist',[r['id'] for r in c.templates.rows])
        self.assertFalse(c.toolSettings.snapshot()[1]('keystone_science_stats'))
        c.setConversationMode('work')
        self.assertEqual(c.templates.activeId,copy)
        c.templates.select('researcher')
        self.assertTrue(c.toolSettings.snapshot()[1]('keystone_public_search'))
        self.assertFalse(c.toolSettings.snapshot()[1]('keystone_science_run'))

    def test_tools_source_choices_persist_and_project_isolation(self):
        c=self.controller()
        s=c.toolSettings
        c.templates.select('scientist')
        self.assertEqual(sum(r['category']=='科研助手' for r in s.rows),6)
        s.setTool('keystone_science_read',False)
        s.setScienceSource('DataCite',False)
        s.setScienceSource('Other',True)
        s.setScienceSource('Crossref',False)
        other=self.controller()
        self.assertEqual(other.toolSettings.scienceSources,['OpenAlex','arXiv','ToolUniverse'])
        self.assertFalse(other.toolSettings.snapshot()[1]('keystone_science_read'))
        s.refreshProject()
        self.assertFalse(any(r['category']=='科研助手' for r in s.rows))
        s.refresh()
        s.setAll(False)
        self.assertFalse(s.snapshot()[0])
        s.setAll(True)
        s.setEnabled(False)
        self.assertFalse(s.snapshot()[0])

    def test_approval_and_denials(self):
        calls=[]
        def accept(*args): calls.append(args);return True
        for name in SCIENCE_TOOLS:
            authorize('sandbox',self.root,'keystone_'+name,{},accept,template=self.role)
        self.assertFalse(calls)
        authorize('manual',self.root,'keystone_science_run',{'query':'stars'},accept,template=self.role)
        authorize('full',self.root,'write_file',{'path':'report.md'},accept,template=self.role)
        self.assertEqual([args[0] for args in calls],['science_run','write_file'])
        for name in ('shell_exec','generate_image','mcp_unselected','project_plugin_any','delete_file'):
            with self.assertRaises(PermissionError):
                authorize('full',self.root,name,{},accept,template=self.role)
        with self.assertRaises(PermissionError):
            authorize('full',self.root,'write_file',{'path':'../report.md'},accept,template=self.role)
        for role in (None,get_template('researcher')):
            with self.assertRaises(PermissionError):
                authorize('full',self.root,'keystone_science_run',{},accept,template=role)

    def test_discovery_and_gateway_spoof(self):
        self.assertEqual({r['tool'] for r in self.use('search')['tools']},set(lit.PROVIDERS))
        self.assertIn('papers',[r['tool'] for r in self.use('search',query='论文')['tools']])
        self.assertEqual(self.use('info',tool='doi')['parameters']['required'],['tool','query'])
        self.fetch.assert_not_called()
        schemas=[{'type':'function','function':{'name':name}} for name in ('keystone_science_run','science_run')]
        self.assertEqual(tool_schemas(schemas,{}),[])
        self.assertEqual(tool_schemas(schemas,{'keystone_science_run':(schemas[0],('service','science_run'))}),[])
        self.assertEqual(len(tool_schemas(schemas,tools.catalog())),6)

    def test_federated_search_record_recall_and_duplicate_doi(self):
        result=self.use('run',tool='papers',query='light',start_year=2020,end_year=2024)
        self.assertEqual(len(result['records']),1)
        r=result['records'][0]
        self.assertEqual(r['sources'],['Crossref','OpenAlex'])
        self.assertEqual(r['alternatives']['year'],2023)
        self.assertTrue(r['retracted'])
        self.assertNotIn('abstract',r)
        obj=self.use('read',ref=r['ref'])
        self.assertEqual(obj['record']['abstract'],'Visible light')
        self.assertEqual(obj['retrieval']['query'],'light')
        self.assertEqual(self.fetch.call_count,2)
        citations=self.use('cite',refs=[r['ref'],r['ref']],markers=[2,4])
        self.assertEqual(citations['missing'],[2,4])
        self.assertEqual(citations['uncited'],[1])
        self.assertEqual(len(citations['entries']),1)
        self.assertIn('撤稿',''.join(citations['warnings']))
        bib=self.use('cite',refs=[r['ref']],format='bibtex')
        self.assertIn('Light \\& heat',bib['entries'][0])
        self.assertEqual(self.fetch.call_count,2)

    def test_any_source_failure_keeps_other_records(self):
        def partial(db,*a):
            if db=='Crossref': raise TimeoutError()
            return fetch(db,*a)
        self.fetch.side_effect=partial
        result=self.use('run',tool='papers',query='stars')
        self.assertEqual(result['sources']['Crossref'],{'error':'超时'})
        self.assertEqual(result['records'][0]['sources'],['OpenAlex'])
        self.fetch.side_effect=TimeoutError()
        self.assertFalse(self.agent.call('science_run',dict(tool='papers',query='stars'),self.cancel)['ok'])

    def test_doi_match_and_datacite_fallback(self):
        rec=self.use('run',tool='doi',query='https://doi.org/10.1234/ABC')['records'][0]
        self.assertEqual(rec['doi'],'10.1234/abc')
        self.assertEqual(self.fetch.call_count,1)
        def fallback(db,*a):
            if db=='Crossref':raise HTTPError('url',404,'unknown',{},None)
            return fetch(db,*a)
        self.fetch.side_effect=fallback
        rec=self.use('run',tool='doi',query='doi:10.1234/ABC')['records'][0]
        self.assertEqual(rec['version'],'v1')
        self.assertEqual(rec['license'],'CC BY')
        self.assertFalse(self.agent.call('science_run',dict(tool='doi',query='10.1234/XYZ'),self.cancel)['ok'])

    def test_disabled_provider_never_queried_even_as_backup(self):
        self.agent=tools.ScienceTools(self.root,'S',sources=['OpenAlex'])
        result=self.use('run',tool='papers',query='stars')
        self.assertEqual(list(result['sources']),['OpenAlex'])
        self.assertEqual(self.use('search')['tools'][0]['sources'],['OpenAlex'])
        self.assertEqual(len(self.use('search')['tools']),1)
        for params in [dict(tool='papers',database='Crossref'),dict(tool='doi'),dict(tool='datasets'),dict(tool='preprints')]:
            self.assertFalse(self.agent.call('science_run',dict(query='10.1234/abc',**params),self.cancel)['ok'])
        self.assertEqual(self.fetch.call_count,1)
        self.agent=tools.ScienceTools(self.root,'S',sources=[])
        self.assertEqual(self.use('search')['tools'],[])
        self.assertEqual(self.use('stats',x=[1,2])['x']['mean'],1.5)

    def test_session_only_cache_and_bad_inputs(self):
        ref=self.use('run',tool='preprints',query='stars')['records'][0]['ref']
        item=self.use('read',ref=ref)['record']
        self.assertEqual(item['kind'],'preprint')
        self.assertEqual(item['url'],'https://arxiv.org/abs/2311.00001v2')
        other=tools.ScienceTools(self.root,'session-two')
        self.assertFalse(other.call('science_read',dict(ref=ref),self.cancel)['ok'])
        for key in ['../settings.json','R0000000000000000-8','',1]:
            self.assertFalse(self.agent.call('science_read',dict(ref=key),self.cancel)['ok'])
        self.assertNotIn('abstract',self.use('run',tool='datasets',query='ocean')['records'][0])

    def test_unsupported_calls_cancel_and_demo_are_offline(self):
        for params in (dict(tool='shell',query='x'),dict(tool='doi',query='10.1234/../xyz'),
                       dict(tool='doi',query='https://example.org'),dict(tool='papers',query='x',limit=True),
                       dict(tool='papers',query='x',start_year=2020,end_year=2009),dict(tool='papers',query='file://private'),
                       dict(tool='papers',query=r'D:\docs\private'),dict(tool='papers',query='SECRET_REF'),
                       dict(tool='doi',query='10.1234/abc',url='https://example.org')):
            self.assertFalse(self.agent.call('science_run',params,self.cancel)['ok'],params)
        args=dict(tool='papers',query='stars')
        demo=tools.ScienceTools(self.root,'preview',demo=True)
        self.assertFalse(demo.call('science_run',args,self.cancel)['ok'])
        self.cancel.set()
        self.assertFalse(self.agent.call('science_run',args,self.cancel)['ok'])
        self.fetch.assert_not_called()

    def test_bad_xml_and_oversized_remote_response(self):
        for feed in (b'<!DOCTYPE feed><feed/>',b'<html>error</html>',b'xyz'):
            self.fetch.return_value=feed
            self.fetch.side_effect=None
            self.assertFalse(self.agent.call('science_run',dict(tool='preprints',query='x'),self.cancel)['ok'])
        with patch.object(lit,'open_response') as opening:
            opening.return_value.__enter__.return_value.read.return_value=b'x'*(lit._MAX_BYTES+1)
            with self.assertRaises(ValueError):
                lit._get(lit._request('Crossref','heat',1,None,None,False),self.cancel)

    def test_stats_units_and_degenerate_series(self):
        st=self.use('stats',x=[1,2,3],y=[-2,-4,-6])
        self.assertAlmostEqual(st['pearson_r'],-1)
        self.assertAlmostEqual(st['x']['sample_sd'],1)
        self.assertAlmostEqual(st['x']['sem'],1/(3**.5))
        self.assertEqual(st['slope'],-2)
        self.assertAlmostEqual(st['r_squared'],1)
        for args in (dict(x=[1]),dict(x=[True,2]),dict(x=[-1,float('nan')]),dict(x=[1,2,3],y=[2,3]),
                     dict(x=[1,1,1],y=[2,3,4]),dict(x=[1,2,3],y=[5,5,5])):
            self.assertFalse(self.agent.call('science_stats',args,self.cancel)['ok'])

    def test_actual_work_turn_and_no_chat_prompt_leak(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),Gateway)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Gateway.requests, Gateway.fail=[],False
        c=self.controller()
        c.setGateway(f'http://127.0.0.1:{server.server_port}')
        until(lambda:c.connected)
        c.templates.select('scientist')
        c.mcp_tools=lambda:(tools.catalog(),None)
        c.tool_authorizer=lambda:lambda *_:None
        c.toolSettings.setTool('keystone_science_stats',False)
        for mode in ('work','chat'):
            c.setConversationMode(mode)
            c.draft='查找论文'
            c.send()
            until(lambda:not c.busy)
            self.assertFalse(c.error)
            sent=Gateway.requests[-1]
            names=[r['function']['name'] for r in sent.get('tools',[])]
            self.assertEqual('科研助手' in sent['messages'][0]['content'],mode=='work')
            self.assertEqual('keystone_science_run' in names,mode=='work')
            self.assertNotIn('keystone_science_stats',names)
            c.newSession()
