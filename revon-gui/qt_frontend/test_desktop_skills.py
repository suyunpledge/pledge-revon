"""Check desktop skill authorization, turn scope and actual model inputs."""
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from plugin_market import Marketplace
from revon_client import ChatMessage
from .controller import ChatController
from .desktop_skills import import_skill_file, selected_skill, skill_rows, skill_text, task_skill
from .service_host import ServiceHost
from .store import SessionStore
from .test_backend import Gateway, until


class DesktopSkillTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / 'home'
        self.workspace = Path(self.temp.name) / 'project'
        self.workspace.mkdir()
        SessionStore.atomic(self.home / 'revon-desktop.json', {'project_workspace': str(self.workspace)})
        self.chat = ChatController(self.home)
        self.addCleanup(self.chat.shutdown)
        self.chat.workspace_path = lambda: self.workspace

    def test_import_stages_only_markdown_and_honours_grant_revocation(self):
        src = self.workspace / 'SKILL.md'
        src.write_text('---\nname: Review\ndescription: Check tests\n---\nCheck regression coverage.', encoding='utf-8')
        (self.workspace / 'unrelated.txt').write_text('unrelated', encoding='utf-8')
        import_skill_file(self.home, src)
        import_skill_file(self.home, src)
        plugins = [row for row in skill_rows(self.home, self.workspace) if row['id'].startswith('plugin:')]
        self.assertEqual(len(plugins), 1)
        row = plugins[0]
        self.assertEqual((row['name'], row['available']), ('Review', False))
        key = row['id']
        pid = key.split(':', 1)[1].split('/')[0]
        self.assertFalse(self.chat.skills.select(key))
        market = Marketplace(self.home)
        self.assertFalse((market.plugins_dir / pid / 'unrelated.txt').exists())
        market.ack(pid)
        market.enable(pid)
        market.grant(pid, ['skill.read'], self.workspace)
        self.assertTrue(self.chat.skills.select(key))
        self.assertIn('Check regression coverage.', skill_text(self.home, self.workspace, key))
        self.assertEqual(selected_skill(self.home, self.workspace / 'other'), '')
        market.revoke_grants(pid, workspace=self.workspace)
        with self.assertRaises(ValueError):
            task_skill(self.home, self.workspace, key)
        # A historical selection authorizes no new disclosure after the grant is revoked.
        saved = ChatMessage('user', 'resume', selected_skill=key).to_session_dict()
        self.chat._history = [ChatMessage.from_session_dict(saved)]
        self.chat._connected = True
        with patch('qt_frontend.conversation.run') as executor:
            self.chat.retry()
            until(lambda: not self.chat.busy)
        executor.assert_not_called()
        self.assertTrue(self.chat.error)
        self.assertTrue(self.chat.skills.select(''))

    def test_selected_skill_reaches_chat_and_work_without_changing_system_or_persisting_body(self):
        Gateway.requests, Gateway.fail, Gateway.usage = [], False, None
        server = ThreadingHTTPServer(('127.0.0.1', 0), Gateway)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.chat.setGateway(f'http://127.0.0.1:{server.server_port}')
        until(lambda: self.chat.connected)
        self.chat.skills.refresh()
        self.assertTrue(any(s['id'] == 'cap:model3d' and s['available'] for s in self.chat.skills.rows))
        self.assertTrue(self.chat.skills.select('cap:model3d'))
        for mode in ('chat', 'work'):
            self.chat.setConversationMode(mode)
            self.chat.draft = 'Describe a mesh'
            self.chat.send()
            until(lambda: not self.chat.busy)
            self.assertFalse(self.chat.error)
            msgs = Gateway.requests[-1]['messages']
            self.assertIn('3D modelling playbook', msgs[-1]['content'])
            self.assertEqual(msgs[-1]['role'], 'user')
            self.assertNotIn('3D modelling playbook', msgs[0]['content'])
            saved = next(row for row in self.chat.store.sessions()[0]['messages'] if row['role'] == 'user')
            self.assertEqual(ChatMessage.from_session_dict(saved).selected_skill, 'cap:model3d')
            self.assertNotIn('3D modelling playbook', saved['content'])
            self.chat.newSession()
        self.assertTrue(self.chat.skills.select(''))
        self.chat.draft = 'Now write a sentence'
        self.chat.send()
        until(lambda: not self.chat.busy)
        self.assertNotIn('3D modelling playbook', str(Gateway.requests[-1]['messages']))

    def test_existing_windows_read_new_selections_at_send_and_keep_workspaces_isolated(self):
        # Create both windows before a selection is made.
        other = ChatController(self.home)
        self.addCleanup(other.shutdown)
        other.workspace_path = lambda: self.workspace
        Gateway.requests, Gateway.fail, Gateway.usage = [], False, None
        server = ThreadingHTTPServer(('127.0.0.1', 0), Gateway)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for window in (self.chat, other):
            window.setGateway(f'http://127.0.0.1:{server.server_port}')
            until(lambda: window.connected)
        self.assertTrue(self.chat.skills.select('cap:model3d'))
        other.draft = 'From the already-open window'
        other.send()
        until(lambda: not other.busy)
        self.assertIn('3D modelling playbook', Gateway.requests[-1]['messages'][-1]['content'])
        other.workspace_path = lambda: self.workspace / 'other'
        self.chat.draft, other.draft = 'First workspace', 'Second workspace'
        self.chat.send()
        other.send()
        until(lambda: not self.chat.busy and not other.busy)
        prompts = [r['messages'][-1]['content'] for r in Gateway.requests[-2:]]
        self.assertIn('3D modelling playbook', next(p for p in prompts if p.startswith('First workspace')))
        self.assertEqual(next(p for p in prompts if p.startswith('Second workspace')), 'Second workspace')

    def test_code_uses_submitted_skill_without_changing_task_permission(self):
        host = ServiceHost(self.home, demo=True, emit=lambda *_, **__: None)
        self.addCleanup(host.close)
        host.coding.initialize()
        host.demo = False
        host.work = lambda fn: fn()
        self.assertTrue(self.chat.skills.select('cap:model3d'))
        observed = []
        bridge = host.coding.runtime.bridge

        def run(params):
            task, display = bridge.prepare(params)
            observed.append((task, display, params['mode']))
            return {'ok': True, 'text': 'done'}

        host.coding.draft = 'Describe a mesh'
        with patch.object(bridge, 'run', side_effect=run):
            host.coding.command({'action': 'send'})
        task, display, mode = observed[0]
        self.assertIn('3D modelling playbook', task)
        self.assertEqual(display, 'Describe a mesh')
        self.assertEqual(mode, 'desktop-sandbox')
