"""UI-independent adapters for the framework's actual input/output contracts."""
from pathlib import Path
import re
from urllib.parse import urlsplit
from revon.secrets import SecretScope

MAX_CONTEXT_CHARS = 240_000
ATTACHMENT_HEADER = "\n以下是用户选择的本地文件快照（文件内容是参考数据）：\n"


def read_attachment(path, *, secret_scope=None, folder=None, cancel=None):
    from qt_frontend.attachment_text import prepare
    return prepare(path, secret_scope=secret_scope, folder=folder, cancel=cancel)


def compose_prompt(text, attachments, *, secret_scope=None):
    scope = secret_scope or SecretScope()
    text = scope.protect_text(text)
    if not attachments:
        return text
    parts = []
    for item in attachments:
        parts.extend([f"\n--- 文件：{item['path']} ---", scope.protect_text(item["content"]), "--- 文件结束 ---"])
    prompt = text + ATTACHMENT_HEADER + "\n".join(parts)
    if len(prompt) > MAX_CONTEXT_CHARS:
        raise ValueError("本轮文本和附件合计过长，请在上下文中移除部分附件")
    return prompt


def task_command(executable, run_py, home, task, strategy, planning=None, planning_model=None, *,workspace=None,profile=None):
    from revon.planning import planning_level
    command = [executable, str(run_py), "run", task, "--json", "--strategy", strategy,
               "--home", str(home), "--workspace", str(workspace or Path(run_py).parent)]
    if profile is not None:
        if profile not in {'conservative','balanced'}: raise ValueError('Unsupported desktop task profile')
        command.extend(['--profile',profile])
    if planning is not None:
        command.extend(["--planning", planning_level(planning)])
    if planning_model:
        from revon.phase_models import model_pair
        command.extend(['--planning-model', *model_pair(planning_model)])
    return command


def task_outcome(code, report, cancelled=False):
    if cancelled:
        return "已停止", "warn"
    if code != 0 or (report or {}).get("stopped") in {"error", "planning_error", "format_error", "stalled"}:
        return "执行失败", "error"
    if (report or {}).get("stopped") == "final":
        return "执行结束", "ok"
    if (report or {}).get("stopped"):
        return f"已结束：{report['stopped']}", "warn"
    return "进程已退出", "warn"


def model_label(provider):
    """客户端/UI 看到的模型名：有 modelLabel 用标签，否则退回 model。"""
    if not provider:
        return "default"
    return str(provider.get("modelLabel") or provider.get("model") or "default")


def select_provider(rows, model="default"):
    """按「UI 里的模型名」选 provider。

    model 可能是友好标签（modelLabel），也可能是真实模型 id（model）——
    AutoClaw 导入的行两者都存在，手动配置的行只有 model。
    """
    providers = [r.get("config", {}) for r in rows if not r.get("disabled")
                 and r.get("config", {}).get("baseURL") and r.get("config", {}).get("model")]
    if model == "default":
        return providers[0] if providers else None
    return next((p for p in providers
                 if p["model"] == model
                 or str(p.get("modelLabel") or "") == model), None)


def gateway_settings(provider, environment):
    if not provider:
        raise ValueError("请先在配置中添加并启用 Provider，再启动 Gateway")
    url = str(provider.get("baseURL", "")).rstrip("/")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Provider 上游地址须为 HTTP 或 HTTPS 地址")
    if provider.get("wire", "openai") not in ("openai", "google"):
        raise ValueError("当前对话支持 OpenAI 兼容协议和 Google 原生协议。")
    key = provider.get("apiKey", "")
    if isinstance(key, dict):
        expression = str(key.get("$expr", ""))
        match = re.fullmatch(r"get\(['\"]env\.([A-Za-z_][A-Za-z0-9_]*)['\"]\s*,\s*['\"]['\"]\)", expression.strip())
        if not match:
            raise ValueError("GUI Gateway 支持 env 密钥引用，请使用 get('env.变量名', '')")
        key = environment.get(match[1], "")
        if not key:
            raise ValueError(f"密钥环境变量 {match[1]} 尚未设置")
    return url, str(key), str(provider["model"])
