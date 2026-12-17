"""桌面版模型接入（Coding 上手清单第 ① 步）：选厂商 → 粘贴密钥 → 测试连接 → 保存。

写入格式与 Work Mode「配置API」/ AutoClaw 导入完全一致：
  * 用户层 ``<home>/revon.patch.json`` 追加或覆盖一行
    ``{"id": <vendor>, "name": "provider:<vendor>", "config": {...}}``，
    ``apiKey`` 只存 ``{"$expr": "get('env.REVON_<ID>_KEY', '')"}`` 引用；
  * 明文密钥只进密钥库（``secret_store``，``~/.revon/secrets.json``）。
Coding 的 ``ModelSettingsSource`` 与 Work Mode 读的都是这两处，保存后两边
同时可见。本模块不依赖 Tk，可单测。
"""
from __future__ import annotations

import copy
import http.client
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from revon import stepfun
from revon.secret_http import open_authenticated
from revon.route_capabilities import effective_capabilities, native_token_limits
from revon.opencode import USER_AGENT as OPENCODE_USER_AGENT, model_list_url

from config_model import load_user_layer, save_user_layer
from provider_catalog import BY_KEY


@dataclass(frozen=True)
class Vendor:
    id: str
    name: str
    blurb: str
    base_url: str
    models: tuple[str, ...]
    console: str = ""
    wire: str = "openai"
    keyless: bool = False
    badge: str = ""
    color: str = "#2A2F3A"
    letter: str = ""
    aliases: tuple[str, ...] = field(default_factory=tuple)


def _catalog_vendor(vendor_id, blurb, models, console, *, color, letter):
    preset = BY_KEY[vendor_id]
    return Vendor(vendor_id, preset.name, blurb, preset.plans[0].base_url, models, console,
                  color=color, letter=letter, aliases=preset.aliases)


# 第一项为推荐默认。
VENDORS: tuple[Vendor, ...] = (
    Vendor("deepseek", "DeepSeek", "写代码强·便宜", "https://api.deepseek.com",
           ("deepseek-chat", "deepseek-reasoner"), "https://platform.deepseek.com/api_keys",
           badge="推荐", color="#4D6BFE", letter="D"),
    _catalog_vendor("openai", "GPT 系列模型", ("gpt-6.1-sol",),
                    "https://platform.openai.com/api-keys", color="#367D71", letter="O"),
    Vendor("google", "Google Gemini", "Gemini 原生协议", BY_KEY["google"].plans[0].base_url,
           ("gemini-4-hydrogen",), "https://aistudio.google.com/apikey", wire="google", letter="G"),
    Vendor("moonshot", "Kimi", "长上下文", "https://api.moonshot.cn/v1",
           ("kimi-k2", "kimi-k2-turbo"), "https://platform.moonshot.cn/console/api-keys",
           color="#1F1F1F", letter="K"),
    Vendor("zhipu", "智谱 GLM", "国内直连", "https://open.bigmodel.cn/api/paas/v4",
           ("GLM-5.3", "glm-4.7"), "https://open.bigmodel.cn/usercenter/apikeys",
           color="#3859FF", letter="智"),
    _catalog_vendor("qwen", "通义千问 · 多地域", ("qwen3-coder-plus", "qwen-plus"),
                    "https://bailian.console.aliyun.com/?apiKey=1", color="#615CED", letter="通"),
    _catalog_vendor(stepfun.PLAN_ID, "Step Plan 套餐 · 三款模型", tuple(stepfun.PLAN_MODELS),
                    "https://platform.stepfun.com", color="#1F7AEC", letter="阶"),
    _catalog_vendor("stepfun", "标准 API · 按量付费", ("step-3.7-flash",),
                    "https://platform.stepfun.com", color="#1F7AEC", letter="阶"),
    _catalog_vendor("openrouter", "多厂商模型路由", ("openrouter/auto",),
                    "https://openrouter.ai/keys", color="#695BE8", letter="O"),
    _catalog_vendor("opencode-go", "Go 订阅套餐", ("kimi-k3", "glm-5.3"),
                    "https://opencode.ai/console", color="#39393C", letter="G"),
    _catalog_vendor("opencode-zen", "OpenCode Console 按量付费", ("kimi-k3", "deepseek-v4-pro"),
                    "https://opencode.ai/console", color="#39393C", letter="Z"),
    _catalog_vendor("qiniu", "七牛云 AI Token API", ("deepseek-v3",),
                    "https://portal.qiniu.com", color="#1664FF", letter="七"),
    _catalog_vendor("volces", "豆包 · 标准 API 与套餐", ("doubao-seed-2-1-pro-260915",),
                    "https://console.volcengine.com/ark", color="#587AFF", letter="火"),
    _catalog_vendor("siliconflow", "中国内地与国际端点", ("Qwen/Qwen3-8B",),
                    "https://cloud.siliconflow.cn", color="#6E29F6", letter="硅"),
    _catalog_vendor("mistral", "Mistral 与 Codestral", ("mistral-small-latest",),
                    "https://console.mistral.ai", color="#B95508", letter="M"),
    _catalog_vendor("together", "Together AI 开源模型", ("MiniMaxAI/MiniMax-M3.1-Flash",),
                    "https://api.together.ai", color="#4270A5", letter="T"),
    Vendor("anthropic", "Claude", "需海外网络", "https://api.anthropic.com",
           ("claude-sonnet-5", "claude-haiku-4-5"), "https://console.anthropic.com/settings/keys",
           wire="anthropic", color="#D97757", letter="A"),
    Vendor("ollama", "本地模型", "Ollama 免密钥", "http://127.0.0.1:11434/v1",
           ("qwen3:8b",), keyless=True, color="#2A2F3A", letter="⌂"),
)


def vendor(vendor_id: str) -> Vendor | None:
    return next((v for v in VENDORS if v.id == vendor_id), None)


def env_name(row_id: str) -> str:
    return "REVON_" + row_id.upper().replace("-", "_") + "_KEY"


def _is_model_row(row) -> bool:
    if not isinstance(row, dict) or row.get("disabled"):
        return False
    name = str(row.get("name") or "")
    config = row.get("config") if isinstance(row.get("config"), dict) else {}
    return name.startswith("provider:") or "baseURL" in config or "base_url" in config


def configured_models(home: Path) -> list[str]:
    """用户层里已启用的模型行 id（不检查密钥是否有效——那是运行时的事）。"""
    try:
        rows = load_user_layer(Path(home))
    except (OSError, ValueError):
        return []
    return [row["id"] for row in rows if _is_model_row(row)]


DEFAULT_VENDOR = "deepseek"
DEFAULT_TEMPERATURE = 0.7


def _connection(vendor_id, api_key, base_url, *, testing=False):
    v = vendor(vendor_id)
    if v is None:
        raise ValueError("请选择模型厂商。")
    address = check_address(v.base_url if base_url is None else base_url)
    check_step_route(v.id, address, v.wire)
    if v.id == "stepfun" and stepfun.is_plan(address):
        raise ValueError("请选择「阶跃星辰 Step Plan」，套餐密钥与标准 API 分开保存。")
    if testing and model_list_url(address):
        return v, "", address
    key = api_key.strip()
    if not v.keyless and not key:
        raise ValueError("请先粘贴 API 密钥。")
    check_key(key)
    return v, "" if v.keyless else key, address


def check_step_route(vendor_id, address, wire):
    if vendor_id == stepfun.PLAN_ID and (not stepfun.is_plan(address) or wire != "openai"):
        raise ValueError("Step Plan 仅使用套餐专用地址和 OpenAI 兼容协议。请为其他地址单独添加供应商。")


def check_key(key: str) -> None:
    if any(ch.isspace() or ord(ch) < 32 for ch in key):
        raise ValueError("密钥里有空格或换行，请重新复制。")


def check_address(base_url: str) -> str:
    """Normalised HTTP(S) API base without credentials, query or fragment."""
    address = str(base_url).strip().rstrip("/")
    try:
        parsed = urlsplit(address)
        parsed.port
        valid = (parsed.scheme in ("http", "https") and parsed.hostname
                 and parsed.username is None and parsed.password is None
                 and not any(ch.isspace() or ord(ch) < 32 for ch in address)
                 and not any(ch in address for ch in ("?", "#", chr(92))))
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("请输入有效的 HTTP / HTTPS 接口地址，不含账号、参数或片段。")
    return address


def _wire_for(v, address):
    preset = BY_KEY.get(v.id)
    if v.wire == 'google' and preset:
        for plan in preset.plans:
            if plan.usable and plan.base_url.rstrip("/") == address:
                return plan.wire
    return v.wire


def token_fields(config, model):
    by_model = config.get("modelCapabilities")
    declared = by_model.get(model) if isinstance(by_model, dict) else None
    declared = declared if isinstance(declared, dict) else {}
    fields = {key: str(declared.get(key, "")) for key in ("contextWindow", "outputTokenBudget")}
    if declared.get("maxInputTokens") and "contextWindow" not in declared:
        fields["legacyInput"] = str(declared["maxInputTokens"])
    address, wire = config.get("baseURL", ""), config.get("wire", "openai")
    native = native_token_limits(address, model, wire) if config.get("adapt", True) else {}
    route = config.get("routeCapabilities")
    route = route if isinstance(route, dict) else {}
    windows = [n for n in (native.get("contextWindow"), route.get("contextWindow")) if type(n) is int and n > 0]
    if windows:
        fields["automaticContext"] = str(min(windows))
    if native:
        spec = stepfun.plan_model(address, model, wire)
        ceilings = (native["maxOutputTokens"], declared.get("maxOutputTokens"),
                    route.get("maxOutputTokens"), route.get("outputTokenBudget"))
        ceiling = min(n for n in ceilings if type(n) is int and n > 0)
        fields["automaticOutput"] = str(min(ceiling, spec.default_output) if spec else ceiling)
        if spec:
            fields["contextCeiling"] = fields["automaticContext"]
            fields["outputCeiling"] = str(ceiling)
    return fields


def set_token_fields(config, model, values):
    """Apply edits only to this wire model, preserving unrelated capability declarations."""
    by_model = config.get("modelCapabilities", {})
    if not isinstance(by_model, dict) or not isinstance(by_model.get(model, {}), dict):
        raise ValueError("模型能力配置格式错误，请检查 modelCapabilities。")
    by_model = dict(by_model)
    caps = dict(by_model.get(model, {}))
    labels = (("contextWindow", "上下文长度"), ("outputTokenBudget", "最大输出长度"))
    for field, label in labels:
        if field not in values:
            continue
        value = str(values[field]).strip()
        if not value:
            caps.pop(field, None)
            continue
        match = re.fullmatch(r"([0-9]+)([kKmM]?)", value)
        if not match or len(match[1]) > 15 or int(match[1]) == 0:
            raise ValueError(f"{label}需为正整数，可填写 128K 或 1M，也可清空恢复自动。")
        number, unit = int(match[1]), match[2].lower()
        caps[field] = 384000 if (number, unit) == (384, "k") else number * {"": 1, "k": 1024, "m": 1048576}[unit]
    if "contextWindow" in caps and "contextWindow" not in by_model.get(model, {}):
        caps.pop("maxInputTokens", None)
    route = config.get("routeCapabilities") or {}
    effective = effective_capabilities(native_token_limits(config.get("baseURL", ""), model, config.get("wire", "openai")),
                                       effective_capabilities(route, caps))
    for field, label in labels:
        if field in caps and caps[field] > effective[field]:
            raise ValueError(f"{label}超过当前接口可用上限 {effective[field]} tokens。")
    output = caps.get("outputTokenBudget", 0)
    if output > effective.get("maxOutputTokens", output):
        raise ValueError(f"最大输出长度超过当前模型上限 {effective['maxOutputTokens']} tokens。")
    if output > effective.get("contextWindow", output):
        raise ValueError("最大输出长度不能超过上下文长度。")
    if caps:
        by_model[model] = caps
    else:
        by_model.pop(model, None)
    if by_model:
        config["modelCapabilities"] = by_model
    else:
        config.pop("modelCapabilities", None)


def apply_key(home: Path, vendor_id: str, api_key: str, *, model: str | None = None,
              base_url: str | None = None, temperature: float | str | None = None,
              credential_path: Path | None = None, token_limits: dict | None = None) -> dict:
    """写入（或覆盖）一个厂商的模型行，并把密钥存进密钥库。

    返回 ``{"ok": True, "row_id", "model"}`` 或 ``{"ok": False, "error"}``；
    任何一步失败都不留半截配置：先存密钥，再原子写用户层。
    """
    try:
        v, key, address = _connection(vendor_id, api_key, base_url)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    chosen = (model or v.models[0]).strip()
    if not chosen or any(ch in chosen for ch in ("\r", "\n", ",")):
        return {"ok": False, "error": "请输入有效的模型 ID。"}
    wire = _wire_for(v, address)
    if wire == "google":
        from revon.google_native import endpoint
        try:
            endpoint(address, chosen)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
    if temperature is not None:
        try:
            temperature = float(temperature)
            if not 0 <= temperature <= 2:
                raise ValueError
        except (ValueError, TypeError):
            return {"ok": False, "error": "温度需是 0 到 2 之间的数字。"}
    home = Path(home)
    try:
        latest = load_user_layer(home)
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": f"读取模型配置失败：{exc}"}
    rows = copy.deepcopy(latest)
    row = next((r for r in rows if r.get("id") == v.id), None)
    if row is None:
        row = {"id": v.id, "name": f"provider:{v.id}"}
        rows.append(row)
    config = dict(row.get("config") or {})
    if v.id == stepfun.PLAN_ID:
        extras = config.get("models") or []
        if not isinstance(extras, list) or not all(isinstance(item, str) for item in extras):
            return {"ok": False, "error": "Step Plan 模型列表格式错误，原配置已保留。"}
        config["models"] = list(dict.fromkeys([*v.models, *extras]))
        if config.get("smallModel") == config.get("model"):
            config["smallModel"] = chosen
    config.update(wire=wire, baseURL=address, model=chosen)
    if token_limits:
        try:
            set_token_fields(config, chosen, token_limits)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
    if temperature is not None:
        config["temperature"] = temperature
    config.setdefault("smallModel", chosen)
    if v.keyless:
        config.pop("apiKey", None)
    else:
        config["apiKey"] = {"$expr": f"get('env.{env_name(v.id)}', '')"}
    row["config"] = config
    row.pop("disabled", None)
    try:
        import secret_store
        if v.keyless:
            save_user_layer(home, rows, expected_rows=latest)
        else:
            with secret_store.update_provider(v.id, key, path=credential_path):
                save_user_layer(home, rows, expected_rows=latest)
    except (OSError, ValueError):
        return {"ok": False, "error": "保存失败，请检查配置文件并重试。"}
    return {"ok": True, "row_id": v.id, "model": chosen, "wire": config["wire"]}


def test_connection(vendor_id: str, api_key: str, *, base_url: str | None = None,
                    timeout: float = 8.0, opener=open_authenticated) -> dict:
    """Probe the selected provider's model directory without following redirects."""
    try:
        v, key, address = _connection(vendor_id, api_key, base_url, testing=True)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    return probe(address, key, wire=_wire_for(v, address), keyless=v.keyless, timeout=timeout, opener=opener)


def verify_model(row_id, config, *, home, opener=open_authenticated):
    """One short inference on the selected route, using the normal protocol adapter."""
    from revon.config import Config
    from revon.model import HttpTransport, ModelRouter, TransportError
    from revon.provider_errors import HINTS

    model = config['model']
    route = Config()
    route.apply_patch([{'id': row_id, 'name': 'provider:verify', 'config': config}])
    transport = HttpTransport(timeout=30, response_opener=opener, history_home=home)
    provider = ModelRouter.from_config(route, transport=transport).providers[row_id]
    spec = stepfun.plan_model(provider.base_url, model, provider.wire)
    options = {"max_tokens": 32}
    if spec:
        # A short probe can otherwise finish inside reasoning and never emit an answer.
        limits = provider.capabilities_for_model(model)
        options["max_tokens"] = min(512, limits.get("maxOutputTokens", 512))
        efforts = limits.get("reasoningEfforts", ())
        if efforts:
            options["reasoning_effort"] = efforts[0]
    try:
        text, _, meta = transport.complete(provider, model, [{'role': 'user', 'content': 'Reply OK.'}], **options)
    except TransportError as exc:
        status = f'HTTP {exc.http_status} · ' if exc.http_status else ''
        hint = HINTS.get(exc.error_kind) or '模型调用失败，请检查模型 ID、接口和请求记录。'
        return {'ok': False, 'error': f'{model} · {status}{hint}'}
    if spec and (not text.strip() or meta.get("finish_reason") in ("length", "max_tokens", "content_filter")):
        return {"ok": False, "error": f"{model} 已响应，未返回完整正文。请检查输出长度和套餐状态。"}
    if not (text or meta.get('finish_reason') or meta['assistant_message'].get('reasoning_content')):
        return {'ok': False, 'error': f'{model} 的接口已响应，但未返回有效的推理结果。'}
    return {'ok': True, 'message': f'{model} 已通过推理验证。'}


def probe(address: str, key: str, *, wire: str = "openai", keyless: bool = False,
          timeout: float = 8.0, opener=open_authenticated) -> dict:
    """GET <base>/models with the given credential; shared by setup and row editing."""
    from revon.cache_affinity import official_openai_base
    address = official_openai_base(address, wire) or address
    public_list = model_list_url(address)
    if wire == "anthropic" and not urlsplit(address).path.endswith("/v1"):
        address += "/v1"
    if wire == "google":
        from revon.google_native import api_base
        try:
            address = api_base(address)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
    url = public_list or address + "/models"
    headers = {"Accept": "application/json"}
    if public_list:
        headers["User-Agent"] = OPENCODE_USER_AGENT
    else:
        if wire == "anthropic":
            headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        elif wire == "google":
            headers["x-goog-api-key"] = key
        elif key:
            headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(url, headers=headers, method="GET")
    max_bytes = 4 * 1024 * 1024
    try:
        with opener(request, timeout=timeout) as response:
            body = response.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        from revon.provider_errors import HINTS, provider_error_kind
        try:
            kind = provider_error_kind(exc.code, exc.read(4096))
        except (OSError, http.client.HTTPException):
            kind = provider_error_kind(exc.code)
        finally:
            exc.close()
        if public_list:
            return {"ok": False, "error": f"OpenCode 公开模型目录返回 HTTP {exc.code}，请稍后再试。"}
        if kind:
            return {"ok": False, "error": f"模型目录 HTTP {exc.code} · {HINTS[kind]}"}
        return {"ok": False, "error": f"服务返回 {exc.code}，可以先保存，稍后再试"}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        hint = "本地 Ollama 没有运行" if keyless else "网络连不上该厂商（海外厂商可能需要代理）"
        return {"ok": False, "error": f"{hint}，请检查接口地址。"}
    if len(body) > max_bytes:
        return {"ok": False, "error": "模型列表超过 4 MiB，无法验证。可以先保存配置。"}
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        data = None
    models = data.get("data", data.get("models")) if isinstance(data, dict) and not data.get("error") else None
    if isinstance(models, list):
        found = set()
        for item in models:
            if isinstance(item, dict):
                item = item.get("id") or item.get("name") or item.get("model")
            if not isinstance(item, str) or not item.strip():
                break
            found.add(item.strip())
        else:
            if wire == "openai" and stepfun.is_plan(address):
                missing = [name for name in stepfun.PLAN_MODELS if name not in found]
                if missing:
                    return {"ok": False, "error": "Step Plan 目录未列出 " + "、".join(missing) + "。请核对套餐或单独验证模型。"}
                return {"ok": True, "message": "Step Plan 已列出全部三款模型。可点击「验证模型」测试实际调用。"}
            if public_list:
                return {"ok": True, "message": f"已连接公开目录，共 {len(models)} 个模型。密钥和套餐权限将在调用模型时验证。"}
            return {"ok": True, "message": f"模型目录已连接，共 {len(models)} 个模型。推理权限需要单独验证。"}
    return {"ok": False, "error": "接口已响应，但未返回有效的模型列表。请检查接口地址。"}
