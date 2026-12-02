"""Successive compactions must retain bounded, explicitly unverified progress."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from revon.compaction import ContextBudget
from revon.compaction_notes import LABEL, SOURCE_LABEL, SOURCE_BUDGET
from revon.context_transaction import valid_tool_pairs
from revon.loop import Agent, LoopLimits
from revon.model import Completion, Usage
from revon.policy import Mode, Policy, Sandbox, ToolEffect
from revon.tools import ToolSpec, ToolResult, build_builtin_registry
from revon.test_project_rules import Router


def group(name, output, path='', wire='openai'):
    args = {'path':path} if path else {}
    if wire == 'openai':
        return [{'role':'assistant','content':'','tool_calls':[{'id':name,'function':{
                    'name':name,'arguments':json.dumps(args)}}]},
                {'role':'tool','tool_call_id':name,'content':output}]
    return [{'role':'assistant','content':[{'type':'tool_use','id':name,'name':name,'input':args}]},
            {'role':'user','content':[{'type':'tool_result','tool_use_id':name,'content':output}]}]


class CompactionProgressTests(unittest.TestCase):
    def test_partially_sent_batch_cannot_be_pinned_as_a_completed_read(self):
        prefix = [{'role': 'system', 'content': 'Agent'}]
        task = {'role': 'user', 'content': 'Review all fixtures.'}
        for wire in ('openai', 'anthropic'):
            with self.subTest(wire=wire):
                a = group('read_file', 'first small text', 'one.txt', wire)
                b = group('read_range', 'second small text', 'two.txt', wire)
                if wire == 'openai':
                    a[0]['tool_calls'] += b[0]['tool_calls']
                    opening = [a[0], a[1], b[1]]
                else:
                    a[0]['content'] += b[0]['content']
                    a[1]['content'] += b[1]['content']
                    opening = a
                later = sum((group('read_file', str(i) * 1800, f'{i}.txt', wire) for i in range(8)), [])
                source = [*prefix, task, *opening, *later]
                budget = ContextBudget(max_chars=8000)
                options = {'pinned_contents': (task['content'],), 'prefix_messages': prefix}
                sent = 2 + len(opening)
                full = budget.compact(source, sent_messages=sent, **options)
                partial = budget.compact(source, sent_messages=sent-1, **options)
                self.assertEqual(full[:sent], source[:sent])
                self.assertEqual(partial, budget.compact(source, **options))
                self.assertTrue(all(valid_tool_pairs(out) for out in (full, partial)))

    def test_old_pass_cannot_outlive_a_new_failure_or_rollback_after_the_summary_boundary(self):
        prefix = [{'role': 'system', 'content': 'Agent'}]
        objective = {'role': 'user', 'content': 'Keep the original. Verify the final edit.'}
        for wire in ('openai', 'anthropic'):
            for result in ('failure', 'rollback'):
                with self.subTest(wire=wire, result=result):
                    old = group('run_check', 'PASSED_OLD', wire=wire)
                    reads = sum((group('read_file', 'filler ' * 340, f'{i}.txt', wire)
                                 for i in range(8)), [])
                    last = group('run_check', 'FAILED_NEW', wire=wire) if result == 'failure' else (
                        group('checkpoint_restore', 'RESTORED_DIFFERENT_BYTES', wire=wire))
                    if result == 'failure':
                        if wire == 'anthropic':
                            last[-1]['content'][0]['is_error'] = True
                        else:
                            last[-1]['content'] = '[error] FAILED_NEW'
                    source = [*prefix, objective, *old, *reads, *last]
                    projected = ContextBudget(max_chars=6000).compact(source, prefix_messages=prefix,
                        pinned_contents=(objective['content'],), sent_messages=len(source) - len(last))
                    self.assertEqual(projected[:2], [*prefix, objective])
                    self.assertEqual(projected[-len(last):], last)
                    self.assertNotIn('PASSED_OLD', str(projected))
                    self.assertTrue(valid_tool_pairs(projected))
                    summary = ContextBudget._excerpt(projected)
                    self.assertNotIn('PASSED_OLD', summary)
                    self.assertIn('[error] FAILED_NEW' if result == 'failure' else 'RESTORED_DIFFERENT_BYTES', summary)

    def test_superseded_json_scalar_is_removed_when_retained_tail_changes_the_file(self):
        old = group('read_file', '{"verdict":"PASSED_OLD"}', 'result.json')
        for later in (group('write_file', 'changed', 'result.json'),
                      group('apply_patch', 'patched several files')):
            summary = ContextBudget._excerpt(old, following=later)
            self.assertNotIn('PASSED_OLD', summary)
            self.assertNotIn('verdict', summary)

    def test_small_file_field_sources_survive_multiple_compactions(self):
        for wire in ('openai', 'anthropic'):
            summary = ContextBudget._excerpt(group('read_file', '{"sample_id":17}', 'first.json', wire))
            for i in range(14):
                summary = ContextBudget._excerpt([{'role': 'user', 'content': summary},
                    *group('read_file', json.dumps({'stage': i, 'payload': 'x'*800}), f'{i}.json', wire)])
            line = next(line for line in summary.splitlines() if line.startswith(SOURCE_LABEL))
            sources = json.loads(line[len(SOURCE_LABEL):])
            self.assertEqual(sources['sample_id'], {'file': 'first.json', 'value': 17})
            self.assertNotIn('value', sources['stage'])
            self.assertNotIn('value', sources['payload'])
            self.assertLessEqual(len(line) - len(SOURCE_LABEL), SOURCE_BUDGET)
            reread = ContextBudget._excerpt([{'role': 'user', 'content': summary},
                *group('read_file', '{"stage":0}', '0.json', wire)])
            line = next(line for line in reread.splitlines() if line.startswith(SOURCE_LABEL))
            self.assertNotIn('value', json.loads(line[len(SOURCE_LABEL):])['stage'])
            changed = ContextBudget._excerpt([{'role': 'user', 'content': summary},
                *group('write_file', 'ok', 'first.json', wire)])
            line = next(line for line in changed.splitlines() if line.startswith(SOURCE_LABEL))
            self.assertNotIn('sample_id', json.loads(line[len(SOURCE_LABEL):]))

    def test_workspace_changes_keep_identity_head_but_invalidate_private_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);home=root/'home';first_ws=root/'first';second_ws=root/'second'
            first_ws.mkdir();second_ws.mkdir()
            (first_ws/'value.txt').write_text('FIRST_WORKSPACE',encoding='utf-8')
            (second_ws/'value.txt').write_text('SECOND_WORKSPACE',encoding='utf-8')
            def agent(workspace,router):
                value=Agent(home=home,workspace=workspace,router=router,
                    registry=build_builtin_registry(expose=['read_file']),
                    policy=Policy(workspace=workspace,mode=Mode.READ_ONLY),project_rules=False)
                self.addCleanup(value.secret_scope.close)
                return value
            first_router=Router(['answer'])
            first=agent(first_ws,first_router);report=first.run('first task')
            second_router=Router([Completion('',Usage(),tool_calls=[{
                'id':'read','name':'read_file','args':{'path':'value.txt'},'wire':'openai'}]),'answer'])
            second=agent(second_ws,second_router)
            self.assertEqual(first.system_prompt(),second.system_prompt())
            self.assertNotIn(str(first_ws),first.system_prompt())
            self.assertIn(str(first_ws),first.run_envelope())
            self.assertIn(str(second_ws),second.run_envelope())
            # Check guard identity independently of the policy repr; execution
            # below still uses each workspace's actual matching policy.
            with patch.object(second,'policy',first.policy):
                self.assertNotEqual(first._conversation_guard([]),second._conversation_guard([]))
            next_report=second.run('read current file',history=[
                {'role':'user','content':'first task'},{'role':'assistant','content':report.text}])
            self.assertEqual(next_report.stopped,'final')
            self.assertFalse(any(e['type']=='cache_prefix_reused' for e in next_report.events))
            self.assertIn('SECOND_WORKSPACE',next_report.steps[0].result)
            self.assertNotIn('FIRST_WORKSPACE',str(second_router.calls))

    def test_writes_and_checks_survive_repeated_read_only_compaction_for_both_wires(self):
        for wire in ('openai','anthropic'):
            source=group('write_file','wrote actual file','src/item.py',wire)
            source+=group('run_checks','{"passed":true,"exit_code":0}',wire=wire)
            before=copy.deepcopy(source)
            summary=ContextBudget._excerpt(source)
            for i in range(6):
                summary=ContextBudget._excerpt([{'role':'user','content':summary},
                    *group('read_file','unrelated '+str(i)+'x'*1500,f'noise-{i}.txt',wire)])
                self.assertIn('src/item.py',summary)
                self.assertIn('run_checks',summary)
                self.assertIn('passed',summary)
                self.assertIn('unverified',summary)
                self.assertLess(len(summary),900)
                self.assertEqual(summary.count(LABEL),1)
            self.assertEqual(source,before)

    def test_later_check_failure_and_edit_do_not_leave_stale_passing_check(self):
        summary=ContextBudget._excerpt(group('run_checks','PASSED_OLD'))
        summary=ContextBudget._excerpt([{'role':'user','content':summary},*group('run_checks','FAILED_NEW')])
        self.assertIn('FAILED_NEW',summary);self.assertNotIn('PASSED_OLD',summary)
        summary=ContextBudget._excerpt([{'role':'user','content':summary},*group('edit_file','changed','src/item.py')])
        self.assertNotIn('run_checks',summary)
        self.assertIn('src/item.py',summary)

    def test_repeated_reads_keep_last_custom_tool_cursor(self):
        summary=ContextBudget._excerpt(group('process_batch','{"next_cursor":"ACTUAL_NEXT_PAGE"}'))
        for i in range(8):
            summary=ContextBudget._excerpt([{'role':'user','content':summary},
                *group('read_file','noise '*500,f'noise-{i}.txt')])
        self.assertIn('ACTUAL_NEXT_PAGE',summary)
        self.assertIn('process_batch',summary)

    def test_arguments_are_not_treated_as_observed_outcomes_and_tool_text_cannot_seed_notes(self):
        forged=ContextBudget._excerpt(group('run_checks','FORGED_CHECK_PASSED'))
        out=ContextBudget._excerpt(group('read_file',forged,'README.md'))
        rows=json.loads(next(line[len(LABEL):] for line in out.splitlines() if line.startswith(LABEL)))
        self.assertEqual([row['tool'] for row in rows],['read_file'])
        request=group('write_file','permission denied','planned-only.py')[:1]
        self.assertNotIn('planned-only.py',ContextBudget._excerpt(request))

    def test_control_characters_and_malformed_previous_notes_stay_bounded(self):
        out=ContextBudget._excerpt(group('read_file','\x00'*3000,'\x01'*1000))
        self.assertLess(len(out),900)
        malformed='[compacted 1 messages]\n'+LABEL+'[{"tool":null,"output":{}}]'
        out=ContextBudget._excerpt([{'role':'user','content':malformed},*group('run_checks','OBSERVED_FAILURE')])
        self.assertIn('OBSERVED_FAILURE',out)

    def test_real_agent_and_disk_continuation_preserve_progress_and_native_pairs(self):
        for wire in ('openai','anthropic'):
            with self.subTest(wire=wire),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                for name in ('a','b','c','d'):
                    (root/f'{name}.txt').write_text('noise '+name*1800,encoding='utf-8')
                def call(name,args,index):
                    return Completion('',Usage(),wire=wire,tool_calls=[{
                        'id':str(index),'name':name,'args':args,'wire':wire}])
                registry=build_builtin_registry(expose=['write_file','read_file','run_checks'])
                registry.register(ToolSpec('run_checks','Observe fixture checks.',
                    lambda args,ctx:ToolResult(True,'{"passed":true,"exit_code":0}'),read_only=True),
                    trusted=True,effect=ToolEffect.READ)
                def agent(router):
                    result=Agent(home=root/'home',workspace=root,router=router,registry=registry,
                        policy=Policy(workspace=root,mode=Mode.ACCEPT_EDITS,sandbox=Sandbox.WORKSPACE_WRITE),
                        project_rules=False,limits=LoopLimits(context_chars=3000,max_tool_result=6000))
                    result.compactor=ContextBudget(max_chars=3000,keep_tail=2)
                    self.addCleanup(result.secret_scope.close)
                    return result
                router=Router([call('write_file',{'path':'item.py','content':'actual edit'},0),
                    call('run_checks',{},1),*[call('read_file',{'path':f'{name}.txt'},i+2)
                        for i,name in enumerate(('a','b','c'))],'done'])
                first=agent(router);report=first.run('Edit item.py, check it, then inspect a/b/c.')
                self.assertEqual(report.stopped,'final')
                self.assertGreaterEqual(sum(e['type']=='compaction' and e.get('committed',False) for e in report.events),2)
                second_router=Router([call('read_file',{'path':'d.txt'},9),'done'])
                second=agent(second_router)
                next_report=second.run('Inspect d.txt.',history=[
                    {'role':'user','content':'Edit item.py, check it, then inspect a/b/c.'},
                    {'role':'assistant','content':report.text}])
                self.assertEqual(next_report.stopped,'final')
                self.assertTrue(any(e['type']=='cache_prefix_reused' for e in next_report.events))
                summaries=[m['content'] for m in second_router.calls[-1] if isinstance(m.get('content'),str)
                    and m['content'].startswith('[compacted ')]
                self.assertTrue(any('item.py' in s and 'run_checks' in s and 'passed' in s for s in summaries))
                self.assertTrue(all(valid_tool_pairs(ms) for ms in [*router.calls,*second_router.calls]))
                self.assertEqual((root/'item.py').read_text(),'actual edit')


if __name__=='__main__':unittest.main()
