"""Work team context, sharing the legacy sidecar engine without legacy widgets."""
import os
from pathlib import Path
from interaction_model import select_provider
from revon.knowledge import KnowledgeBase
from revon_client import GenerationCancelled
import secret_store
import sub_agent as team
from .store import SessionStore
from .gateway_service import chat_model_routes, model_rows
from revon.compat import desktop_config


def work_context(home, messages, model, cancel, status):
    home = Path(home)
    prompt = next((m.content for m in reversed(messages) if m.role == 'user'), '')
    context = KnowledgeBase(home / 'MEMORY.md').context_for(prompt)
    cfg = team.load_config(home / 'agent-cluster.json')
    mode = SessionStore.read(desktop_config(home), {}).get('team_mode', 'off')
    hints = ('对比', '评测', '评估', '调研', '全面', '多角度', '多方案', '审查', '评审', '利弊', '架构', '选型', 'review', 'compare', 'trade-off')
    if mode == 'off' or mode == 'auto' and len(prompt) < 120 and not any(h in prompt for h in hints):
        return context
    rows = model_rows(home)
    route = chat_model_routes(rows).get(model)
    provider = route[1] if route else select_provider(rows, model)
    environment = {**os.environ, **secret_store.env_for(secret_store.load(path=home / 'secrets.json', strict=True))}
    shared = '\n'.join(f'{m.role}: {m.content[:400]}' for m in messages[-6:]) if cfg['memory_mode'] == 'unified' else None
    options = dict(default_provider=provider, default_model=(provider or {}).get('model', ''), cancel_event=cancel,
                   communication=cfg['communication']['enabled'], communication_rounds=cfg['communication']['rounds'])
    presets = team.enabled_sub_agent_presets(cfg)
    if presets:
        agents = team.build_sub_agents(presets, prompt, context_text=shared,
                                       provider_rows=rows, default_provider=provider)
        status(f'子 Agent 分工 · {len(agents)} 路')
        results = team.run_sub_agents(agents, environment, **options)
        injection = team.sub_agent_injection(results)
    elif cfg['cluster']['enabled']:
        status(f'Agent 协作 · {cfg["cluster"]["count"]} 路')
        results = team.run_cluster(prompt, cfg['cluster']['count'], cfg['cluster']['lanes'], environment,
                                   context_text=shared, provider_rows=rows, **options)
        injection = team.cluster_injection(results)
    else:
        return context
    if cancel.is_set():
        raise GenerationCancelled('已停止')
    labels = []
    for result in results:
        label = '完成' if result.ok else '失败'
        if result.review_error:
            label = '复核失败，保留上轮结果'
        labels.append(f'{result.role} {label}')
    status('协作完成 · ' + ' / '.join(labels))
    return context + '\n' + injection if any(r.ok for r in results) else context
