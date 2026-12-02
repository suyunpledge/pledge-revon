"""Overlapping Agent runs, their persisted continuations, and worker attempt budgets."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
import json
from pathlib import Path
import sys
import tempfile
from threading import Barrier, Event, Lock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import opencode
from .federation import Federation, WorkerSpec
from .loop import Agent
from .model import Completion, Usage
from .policy import Mode, Policy
from .session import Session
from .tools import ToolResult, ToolSpec, build_builtin_registry


class Router:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.requests = []
        self.session_ids = []

    def complete(self, messages, **kwargs):
        self.requests.append(list(messages))
        self.session_ids.append(opencode.request_headers(opencode.ZEN)['x-opencode-session'])
        answer = next(self.answers)
        value = answer() if callable(answer) else answer
        return value if isinstance(value, Completion) else Completion(value, Usage(1, 1, 'test', 'fixture'))


def tool(name, **args):
    return json.dumps({'tool': name, 'args': args})


def native_children(*tasks):
    return Completion('', Usage(1, 1, 'test', 'fixture'), wire='openai', tool_calls=[
        {'id': 'delegate-' + str(i), 'name': 'spawn_subagent', 'args': {'task': item}}
        for i, item in enumerate(tasks)])


class AgentConcurrencyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.workspace = self.root / 'workspace'
        self.workspace.mkdir()

    def agent(self, lane, router, **kwargs):
        journal = Session(self.root / 'sessions' / (lane + '.jsonl'))
        self.addCleanup(journal.close)
        registry = kwargs.pop('registry', None) or build_builtin_registry(expose=['read_file', 'spawn_subagent'])
        agent = Agent(home=self.root / 'home', workspace=self.workspace, session=journal,
                      router=router, registry=registry,
                      policy=Policy(workspace=self.workspace, mode=Mode.ACCEPT_EDITS,
                                    allow=('spawn_subagent',), non_interactive=True),
                      project_rules=False, **kwargs)
        self.addCleanup(agent.secret_scope.close)
        return agent

    def test_identical_visible_turns_resume_only_their_own_tool_results_after_restart(self):
        together = Barrier(2)
        def first(lane):
            def start():
                together.wait(timeout=5)
                return tool('read_file', path=lane + '.txt')
            return start
        lanes = ('north', 'south')
        for lane in lanes:
            (self.workspace / (lane + '.txt')).write_text(lane + '-private-observation', encoding='utf-8')
        routers = [Router(first(lane), 'Observed.') for lane in lanes]
        agents = [self.agent(lane, router) for lane, router in zip(lanes, routers)]
        with ThreadPoolExecutor(2) as pool:
            reports = list(pool.map(lambda a: a.run('Check.'), agents))
        self.assertEqual([r.text for r in reports], ['Observed.'] * 2)
        for agent in agents:
            agent.session.close()
        history = [{'role': 'user', 'content': 'Check.'}, {'role': 'assistant', 'content': 'Observed.'}]
        for lane, other, original in zip(lanes, reversed(lanes), routers):
            router = Router('Done.')
            report = self.agent(lane, router).run('Continue.', history=history)
            self.assertTrue(any(e['type'] == 'cache_prefix_reused' for e in report.events))
            replay = str(router.requests[0])
            self.assertIn(lane + '-private-observation', replay)
            self.assertNotIn(other + '-private-observation', replay)
            self.assertEqual(set(router.session_ids), set(original.session_ids))
        self.assertNotEqual(routers[0].session_ids[0], routers[1].session_ids[0])

    def test_completed_child_uses_own_provider_conversation_and_preserves_parent_snapshot(self):
        child = Router(tool('read_file', path='notes'), 'Child done.')
        (self.workspace / 'notes').write_text('child tool receipt', encoding='utf-8')
        snapshots = []
        def after_child():
            snapshots.append(parent._conversation_prefix._path.read_bytes())
            return 'Parent done.'
        router = Router('Saved.', tool('spawn_subagent', task='Check notes.'), after_child)
        parent = self.agent('parent', router, child_router_factory=lambda *args: child)
        parent.run('Save.')
        before = parent._conversation_prefix._path.read_bytes()
        report = parent.run('Delegate.')
        self.assertEqual(report.text, 'Parent done.')
        self.assertEqual(snapshots, [before])
        self.assertEqual(len(child.session_ids), 2)
        self.assertEqual(len(set(child.session_ids)), 1)
        self.assertTrue(set(child.session_ids).isdisjoint(router.session_ids))
        self.assertTrue(any(e['type'] == 'subagent_result' for e in report.events))

    def test_separate_parents_competing_for_one_shared_spawn_only_run_one_child(self):
        planning = Barrier(2)
        def route(*args):
            planning.wait(timeout=5)
            return Router('child completed')
        quota = [1]
        parents = [self.agent(lane, Router(), child_router_factory=route, budget=quota)
                   for lane in ('a', 'b')]
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda a: a._spawn_handler('child task', ''), parents))
        self.assertEqual(sum(r.ok for r in outcomes), 1)
        self.assertIn('budget exhausted', next(r.error for r in outcomes if not r.ok))
        self.assertEqual(quota, [0])

    def test_failed_child_keeps_known_write_receipt_and_consumed_tokens(self):
        from .pricing import CostLedger
        def failed_response():
            raise ValueError('fixture lost the next model response')
        def route(*_):
            return Router(Completion(tool('write_file', path='once.txt', content='first', append=True),
                                     Usage(9, 8, 'child', 'fixture')), failed_response)
        registry = build_builtin_registry(expose=['spawn_subagent', 'write_file'])
        router = Router(native_children('append once'), 'Child failed after its write.')
        ledger = self.root / 'cost.jsonl'
        agent = self.agent('partial', router, registry=registry, child_router_factory=route,
                           cost_ledger=CostLedger(ledger))
        report = agent.run('Delegate the append.')
        self.assertEqual((self.workspace / 'once.txt').read_text(), 'first')
        self.assertEqual(sum(entry.tokens for entry in CostLedger(ledger).entries), 17 + 4)
        receipt = next(e for e in report.events if e['type'] == 'tool_completed'
                       and e['tool'] == 'write_file')
        self.assertTrue(receipt['ok'])
        self.assertIn(receipt['action_id'], report.steps[0].result)
        self.assertEqual(receipt['run_id'], report.steps[0].meta['child_run_id'])

    def test_waiting_parent_can_cancel_before_any_children_or_budget_are_used(self):
        from . import subagent
        capacity = subagent._SpawnCapacity(4)
        active, release, queued = Barrier(5), Event(), Event()

        def hold():
            active.wait(8)
            self.assertTrue(release.wait(8))
            return 'done'

        tasks = ('one', 'two', 'three', 'four')
        owner = self.agent('owner', Router(native_children(*tasks), 'Owner finished.'),
                           child_router_factory=lambda *_: Router(hold))
        stop, budget, calls = Event(), [4], []
        waiting = self.agent('waiting', Router(native_children(*tasks)), cancellation_event=stop,
                             budget=budget, child_router_factory=lambda *_: calls.append('called'))
        original = waiting._check_cancel

        def watch():
            original()
            if capacity.waiters:
                queued.set()

        with patch.object(subagent, '_spawn_capacity', capacity), patch.object(waiting, '_check_cancel', watch):
            with ThreadPoolExecutor(2) as parents:
                first = parents.submit(owner.run, 'Start four held subtasks.')
                try:
                    active.wait(8)
                    second = parents.submit(waiting.run, 'Queue four independent subtasks.')
                    self.assertTrue(queued.wait(8))
                    stop.set()
                    report = second.result(timeout=4)
                    self.assertEqual(report.stopped, 'cancelled')
                    self.assertEqual((calls, budget, report.steps), ([], [4], []))
                    self.assertFalse(first.done())
                finally:
                    release.set()
                self.assertEqual(first.result(timeout=5).text, 'Owner finished.')
        self.assertEqual(capacity.free, capacity.limit)
        self.assertFalse(capacity.waiters)

    def test_failed_group_drains_its_sibling_before_worker_and_context_reuse(self):
        from . import subagent
        capacity = subagent._SpawnCapacity(2)
        self.addCleanup(capacity.workers.shutdown)
        scope = ContextVar('fixture_owner')
        holding, release, queued = Event(), Event(), Event()
        calls = [SimpleNamespace(name='spawn_subagent', id=i, args={}) for i in ('a', 'b')]

        def invoke(_name, _args, *, tool_call_id, parallel_child):
            if scope.get() == 'first':
                if tool_call_id == 'a':
                    raise RuntimeError('first child failed')
                holding.set()
                self.assertTrue(release.wait(6))
            return scope.get(), tool_call_id, subagent.spawn_lane.get()

        def run(owner, check=None):
            scope.set(owner)
            return subagent.run_spawn_group(calls, 0, invoke, check)

        with patch.object(subagent, '_spawn_capacity', capacity), ThreadPoolExecutor(2) as parents:
            first = parents.submit(run, 'first')
            try:
                self.assertTrue(holding.wait(3))
                second = parents.submit(run, 'second', queued.set)
                self.assertTrue(queued.wait(3))
                self.assertEqual(capacity.free, 0)
                self.assertFalse(first.done())
                self.assertFalse(second.done())
            finally:
                release.set()
            with self.assertRaisesRegex(RuntimeError, 'first child failed'):
                first.result(3)
            self.assertEqual(second.result(3), [('second', 'a', 1), ('second', 'b', 2)])
        self.assertEqual(capacity.free, 2)

    def test_thread_start_failure_cannot_execute_a_previous_groups_queued_work(self):
        from . import subagent
        for failed_start in (1, 2):
            with self.subTest(failed_start=failed_start):
                capacity = subagent._SpawnCapacity(2)
                self.addCleanup(capacity.workers.shutdown)
                created = 0
                original = capacity.workers._adjust_thread_count
                def start():
                    nonlocal created
                    created += 1
                    if created == failed_start:
                        raise RuntimeError('cannot start thread')
                    original()
                def call(identifier):
                    return SimpleNamespace(name='spawn_subagent', args={}, id=identifier)
                seen = []
                def invoke(_name, _args, *, tool_call_id, parallel_child):
                    seen.append(tool_call_id)
                with patch.object(subagent, '_spawn_capacity', capacity):
                    with patch.object(capacity.workers, '_adjust_thread_count', start):
                        with self.assertRaisesRegex(RuntimeError, 'cannot start thread'):
                            subagent.run_spawn_group([call('old-1'), call('old-2')], 0, invoke)
                    self.assertEqual(capacity.free, 2)
                    subagent.run_spawn_group([call('new')], 0, invoke)
                    self.assertEqual(seen, ['new'])

    def test_single_delegation_shares_capacity_and_small_limits_split_batches(self):
        from . import subagent
        with patch.dict('os.environ', REVON_SUBAGENT_WORKERS='1'):
            capacity = subagent._new_spawn_capacity()
        self.addCleanup(capacity.workers.shutdown)
        owner_entered, release, queued = Event(), Event(), Event()
        def hold():
            owner_entered.set()
            self.assertTrue(release.wait(6))
            return 'done'
        owner = self.agent('single', Router(native_children('one'), 'owner finished'),
                           child_router_factory=lambda *_: Router(hold))
        waiting = self.agent('batch', Router(native_children('first', 'second'), 'batch finished'),
                             child_router_factory=lambda *_: Router('ok'))
        check = waiting._check_cancel
        def watch():
            check()
            if capacity.waiters:
                queued.set()
        with patch.object(subagent, '_spawn_capacity', capacity), patch.object(waiting, '_check_cancel', watch):
            with ThreadPoolExecutor(2) as parents:
                first = parents.submit(owner.run, 'delegate one')
                try:
                    self.assertTrue(owner_entered.wait(5))
                    second = parents.submit(waiting.run, 'delegate two')
                    self.assertTrue(queued.wait(5))
                    self.assertEqual(capacity.free, 0)
                    self.assertFalse(second.done())
                finally:
                    release.set()
                self.assertEqual(first.result(6).text, 'owner finished')
                self.assertEqual(second.result(6).text, 'batch finished')
        self.assertEqual(capacity.free, 1)

    def test_cancelled_head_hands_available_slots_to_the_next_parent(self):
        from . import subagent
        capacity = subagent._SpawnCapacity(2)
        self.addCleanup(capacity.workers.shutdown)
        first_waits, second_waits, cancel = Event(), Event(), Event()
        def check():
            first_waits.set()
            if cancel.is_set():
                raise RuntimeError('cancelled')
        def acquire(count, check_cancel):
            with capacity.reserve(count, check_cancel):
                return count
        with ThreadPoolExecutor(2) as parents, capacity.reserve(1, None):
            first = parents.submit(acquire, 2, check)
            self.assertTrue(first_waits.wait(3))
            second = parents.submit(acquire, 1, second_waits.set)
            self.assertTrue(second_waits.wait(3))
            self.assertFalse(second.done())
            cancel.set()
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                first.result(3)
            self.assertEqual(second.result(3), 1)
        self.assertEqual(capacity.free, 2)

    def test_forked_root_does_not_inherit_the_parents_worker_lane(self):
        from . import subagent
        tag = subagent.spawn_lane.set(3)
        try:
            previous = subagent._spawn_capacity
            with patch.object(subagent, '_spawn_capacity', previous), patch.object(subagent, '_budget_lock'):
                subagent._after_fork()
                current = subagent._spawn_capacity
                self.addCleanup(current.workers.shutdown)
                self.assertIsNot(current, previous)
                self.assertEqual(subagent.spawn_lane.get(), 0)
                self.assertEqual(current.free, current.limit)
        finally:
            subagent.spawn_lane.reset(tag)

    def test_native_delegations_overlap_keep_wire_order_and_isolate_child_failure(self):
        together = Barrier(3)
        fast_done = Event()
        class Child:
            def complete(self, messages, **kwargs):
                task = messages[-1]['content']
                together.wait(timeout=5)
                if 'first-task' in task:
                    if not fast_done.wait(5):
                        raise AssertionError('sibling did not finish')
                    text = 'first receipt'
                elif 'broken-task' in task:
                    raise ValueError('fixture child failed')
                else:
                    text = 'third receipt'
                    fast_done.set()
                return Completion(text, Usage(2, 1, 'test', 'fixture'))
        router = Router(native_children('first-task', 'broken-task', 'third-task'), 'Parent finished.')
        agent = self.agent('batch', router, child_router_factory=lambda *_: Child())
        report = agent.run('Delegate the three independent tasks.')
        self.assertEqual(report.text, 'Parent finished.')
        self.assertEqual([s.decision for s in report.steps], ['ok', 'error', 'ok'])
        replies = [m for m in router.requests[-1] if m['role'] == 'tool']
        self.assertEqual([m['tool_call_id'] for m in replies], ['delegate-0', 'delegate-1', 'delegate-2'])
        self.assertIn('first receipt', replies[0]['content'])
        self.assertIn('fixture child failed', replies[1]['content'])
        self.assertIn('third receipt', replies[2]['content'])
        self.assertEqual(len({e['member'] for e in report.events if e['type'] == 'subagent_spawn'}), 3)
        self.assertEqual(len({s.meta['child_run_id'] for s in report.steps}), 3)

    def test_cancelling_parallel_children_never_executes_their_next_write(self):
        together, stop = Barrier(2), Event()
        def held():
            together.wait(timeout=5)
            stop.set()
            return tool('write_file', path='forbidden-after-stop.txt', content='late')
        router = Router(native_children('a', 'b', 'c', 'd', 'queued'))
        registry = build_builtin_registry(expose=['spawn_subagent', 'write_file'])
        agent = self.agent('cancel', router, registry=registry, budget=[2], cancellation_event=stop,
                           child_router_factory=lambda *_: Router(held))
        report = agent.run('Delegate and wait.')
        self.assertEqual(report.stopped, 'cancelled')
        self.assertEqual(len([e for e in report.events if e['type'] == 'subagent_spawn']), 2)
        self.assertFalse((self.workspace / 'forbidden-after-stop.txt').exists())
        self.assertFalse(any(s.args.get('task') == 'queued' for s in report.steps))

    def test_unknown_child_drains_dispatched_peers_and_stops_queued_delegation(self):
        together = Barrier(4)
        class Child:
            def complete(self, messages, **kwargs):
                together.wait(timeout=5)
                answer = tool('fixture_append') if 'uncertain-task' in messages[-1]['content'] else 'verified'
                return Completion(answer, Usage(1, 1, 'test', 'fixture'))
        def fail_after_effect(args, ctx):
            (ctx.workspace / 'side-effect').write_text('executed', encoding='utf-8')
            raise OSError('receipt unavailable')
        registry = build_builtin_registry(expose=['spawn_subagent', 'fixture_append'])
        registry.register(ToolSpec('fixture_append', '', fail_after_effect, read_only=False), trusted=True)
        router = Router(native_children('uncertain-task', 'b', 'c', 'd', 'must remain queued'))
        agent = self.agent('unknown', router, registry=registry, child_router_factory=lambda *_: Child(),
                           budget=[5])
        report = agent.run('Delegate.')
        self.assertEqual(report.stopped, 'unknown_outcome')
        self.assertEqual(len(router.requests), 1)
        self.assertEqual([s.decision for s in report.steps], ['error', 'ok', 'ok', 'ok'])
        self.assertEqual(report.steps[0].meta['execution_state'], 'unknown')
        self.assertEqual((self.workspace / 'side-effect').read_text(), 'executed')
        stop = next(e for e in report.events if e['type'] == 'loop_stop' and not e.get('depth'))
        self.assertEqual(stop['action_id'], report.steps[0].action_id)

    def test_parallel_children_cannot_blindly_overwrite_each_others_new_file(self):
        together = Barrier(2)
        class Child:
            def complete(self, messages, **kwargs):
                if 'tool_result' in messages[-1]['content']:
                    answer = 'finished'
                else:
                    together.wait(timeout=5)
                    body = 'first' if 'first-task' in messages[-1]['content'] else 'second'
                    answer = tool('write_file', path='shared.txt', content=body)
                return Completion(answer, Usage(1, 1, 'test', 'fixture'))
        router = Router(native_children('first-task', 'second-task'), 'Reviewed.')
        registry = build_builtin_registry(expose=['spawn_subagent', 'write_file'])
        agent = self.agent('writers', router, registry=registry, child_router_factory=lambda *_: Child())
        report = agent.run('Write independent results.')
        writes = [e for e in report.events if e['type'] == 'tool_call' and e.get('tool') == 'write_file']
        self.assertEqual(len(writes), 2)
        self.assertEqual(sum(e['ok'] for e in writes), 1)
        self.assertIn('Read the existing file', next(e['result'] for e in writes if not e['ok']))
        self.assertIn((self.workspace / 'shared.txt').read_text(), ['first', 'second'])

    def test_roots_sharing_a_registry_keep_independent_activations_and_local_registrations(self):
        registry = build_builtin_registry()
        a = self.agent('registry-a', Router(), registry=registry)
        b = self.agent('registry-b', Router(), registry=registry)
        spec = next(s for s in registry.all_specs() if s.is_deferred and s.name not in registry.names())
        a.registry.activate(spec.name)
        a.registry.register(ToolSpec('late_tool', '', lambda *_: ToolResult(True)), trusted=True)
        self.assertTrue({spec.name, 'late_tool'} <= set(a.registry.names()))
        self.assertTrue({spec.name, 'late_tool'}.isdisjoint(b.registry.names()))
        self.assertIsNot(a.registry._originals, b.registry._originals)

    def test_parallel_worker_retries_share_the_remaining_attempt(self):
        quota = [3]
        started = Barrier(2)
        counts = {}
        lock = Lock()
        def runner(argv, cwd, env, timeout):
            worker = argv[-1]
            with lock:
                counts[worker] = counts.get(worker, 0) + 1
                first = counts[worker] == 1
            if first:
                started.wait(timeout=5)
            return None, '', True
        fleet = Federation(home=self.root, runner=runner, budget=quota)
        for name in ('a', 'b'):
            fleet.register(WorkerSpec(name, [sys.executable, name], max_attempts=4))
        results = fleet.dispatch_many({'a': 'one', 'b': 'two'})
        self.assertEqual(sorted(counts.values()), [1, 2])
        self.assertEqual(quota, [0])
        self.assertEqual({name: r.attempts for name, r in results.items()}, counts)
        self.assertEqual({r.failure for r in results.values()}, {'timeout'})
        self.assertEqual(fleet.dispatch('a', 'again').attempts, 0)
        records = [json.loads(line) for line in fleet.ledger_path.read_text(encoding='utf-8').splitlines()]
        self.assertEqual({r['worker']: r['attempts'] for r in records}, counts)


if __name__ == '__main__':
    unittest.main()
