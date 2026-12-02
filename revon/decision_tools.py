"""Desktop Code task decisions through its existing model and tool boundaries."""
from functools import partial

from .decisions import DecisionCancelled, NAME, SCHEMA, resolve_decision
from .phase_models import phase_router
from .policy import ToolEffect
from .tools import ToolResult, ToolSpec


def install(agent):
    schema = SCHEMA['function']

    def ask(args, ctx):
        try:
            receipt = ctx.extras['decision_handler'](ctx.secret_scope.protect(args))
        except DecisionCancelled:
            if ctx.cancellation is not None:
                ctx.cancellation.set()
            return ToolResult(False, error='已取消回答。', meta={'error_code': 'cancelled', 'execution_state': 'not_started'})
        return ToolResult(**receipt)

    agent.registry.register(ToolSpec(NAME, schema['description'], ask, schema=schema['parameters'],
                                     required=('question',), no_defer=True), trusted=True, effect=ToolEffect.READ,
                            requires=('decision_handler',))


def code_decision(agent, args, *, mode, task, planner, ask_user):
    return resolve_decision(args, mode=mode, task=task, ask_user=ask_user,
                            ask_model=partial(_ask_model, agent, planner))


def _ask_model(agent, planner, messages):
    agent._check_cancel()
    # Match the executor that actually issued this tool call, including a fallback provider.
    totals = agent._cancel_usage
    if planner:
        pair = planner
    else:
        last = next(row for row in reversed(totals['requests']) if not row.get('phase'))
        pair = (last['provider'], last['model'])
    route = phase_router(agent.phase_catalog, pair, agent.router)
    if planner and agent.prepare_planning_route:
        route = agent.prepare_planning_route(pair, route)
    completion = route.complete(agent.secret_scope.protect(messages), small=False, tools=[], max_tokens=1024,
                                cancel_event=agent.cancellation_event)
    agent._account_auxiliary(completion, totals, 'decision')
    agent._check_cancel()
    if (completion.tool_calls or not completion.text.strip()
            or completion.finish_reason in {'length', 'max_tokens', 'repetition_truncation', 'content_filter'}):
        raise ValueError('决策模型未返回完整的文本回答。')
    return completion.text, 'planning_model' if planner else 'current_model', pair[1]
