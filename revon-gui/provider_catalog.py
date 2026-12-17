# -*- coding: utf-8 -*-
"""供应商预设目录（含订阅套餐端点）。

对标 Cherry Studio / Chatbox 的做法：**每个供应商单独列一条**，而不是让用户
自己在空白框里填 baseURL。每条可以带多个「套餐」——同一个厂商的
标准 API、Coding Plan、Token 套餐往往是**不同的 baseURL**，混在一起会配错。

每个条目的 ``source`` 标明这条 URL 是怎么来的，因为我不想编：

- ``user-config``  直接取自本机正在用的 revon / AutoClaw 配置（最可靠）
- ``docs``         本次查到的官方文档 / 官方仓库说明
- ``unverified``   行业常见值，但我这次没有核到一手来源 —— 界面上会标「待确认」

厂商名与品牌图标复用 ``brand_marks``。
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from types import SimpleNamespace
from urllib.parse import urlsplit
from revon import opencode, stepfun

SOURCE_CONFIRMED = "confirmed"     # 用户直接给定的地址（最权威）
SOURCE_USER = "user-config"        # 取自本机正在用的配置
SOURCE_DOCS = "docs"               # 官方文档 / 官方仓库说明
SOURCE_UNVERIFIED = "unverified"   # 未核到一手来源

SOURCE_LABEL = {
    SOURCE_CONFIRMED: "用户确认",
    SOURCE_USER: "",
    SOURCE_DOCS: "官方文档",
    SOURCE_UNVERIFIED: "待确认",
}


@dataclass(frozen=True)
class Plan:
    """一个接入方式（标准 API / 订阅套餐 / 兼容协议）。

    ``usable=False`` 表示这个地址**本框架用不了**（例如协议不被支持），
    界面上会置灰并说明原因——不生成一份配了也跑不通的模板。
    ``source`` 为空表示继承所属供应商的 ``source``。
    """

    label: str
    base_url: str
    wire: str = "openai"
    note: str = ""
    usable: bool = True
    source: str = ""

    def effective_source(self, preset) -> str:
        return self.source or preset.source


@dataclass(frozen=True)
class ProviderPreset:
    """一个供应商及其各种接入方式。"""

    key: str
    name: str
    brand: str = ""
    aliases: tuple[str, ...] = ()
    plans: tuple[Plan, ...] = field(default_factory=tuple)
    source: str = SOURCE_UNVERIFIED
    docs: str = ""

    @property
    def source_label(self) -> str:
        return SOURCE_LABEL.get(self.source, self.source)


PRESETS: tuple[ProviderPreset, ...] = (
    # ── 国内主流 ────────────────────────────────────────────
    ProviderPreset(
        "deepseek", "深度求索 DeepSeek", "deepseek",
        aliases=("deepseek", "深度求索"),
        source=SOURCE_USER, docs="https://platform.deepseek.com",
        plans=(
            Plan("标准 API", "https://api.deepseek.com"),
        ),
    ),
    ProviderPreset(
        "zhipu", "智谱 BigModel", "glm",
        aliases=("zhipu", "bigmodel", "glm", "智谱"),
        source=SOURCE_USER, docs="https://open.bigmodel.cn",
        plans=(
            Plan("标准 API", "https://open.bigmodel.cn/api/paas/v4"),
            Plan("Coding Plan", "https://open.bigmodel.cn/api/coding/paas/v4",
                 note="GLM Coding 订阅专用端点，与标准 API 不同"),
        ),
    ),
    ProviderPreset(
        "qwen", "千问 AI 平台 / 阿里云百炼", "qwen",
        aliases=("qwen", "dashscope", "bailian", "alibaba", "aliyun", "阿里云", "百炼", "千问"),
        source=SOURCE_USER, docs="https://bailian.console.aliyun.com",
        plans=(
            Plan("中国内地", "https://dashscope.aliyuncs.com/compatible-mode/v1", source=SOURCE_DOCS),
            Plan("国际 · 新加坡", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                 note="使用新加坡地域的 API Key", source=SOURCE_DOCS),
            Plan("中国香港", "https://cn-hongkong.dashscope.aliyuncs.com/compatible-mode/v1",
                 note="使用中国香港地域的 API Key", source=SOURCE_DOCS),
            Plan("美国", "https://dashscope-us.aliyuncs.com/compatible-mode/v1",
                 note="使用美国地域的 API Key", source=SOURCE_DOCS),
            Plan("Token Plan · 北京", "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1", source=SOURCE_USER),
            Plan("千问 Token Plan", "https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1", source=SOURCE_USER),
        ),
    ),
    ProviderPreset(
        "moonshot", "月之暗面 Kimi", "kimi",
        aliases=("moonshot", "kimi", "月之暗面"),
        source=SOURCE_USER, docs="https://platform.moonshot.cn",
        plans=(
            Plan("标准 API", "https://api.moonshot.cn/v1"),
            Plan("Kimi Code 订阅（OpenAI 兼容）", "https://api.kimi.com/coding/v1",
                 note="Kimi Code 订阅制端点"),
            Plan("Kimi Code 订阅（Anthropic 兼容）", "https://api.kimi.com/coding",
                 wire="anthropic", note="同一个订阅的 Messages 协议入口"),
        ),
    ),
    ProviderPreset(
        "minimax", "MiniMax 国内", "minimax",
        aliases=("minimax", "海螺"),
        source=SOURCE_USER, docs="https://platform.minimaxi.com",
        plans=(
            Plan("标准 API", "https://api.minimaxi.com/v1"),
            Plan("Coding Plan", "https://api.minimaxi.com/v1",
                 note="订阅套餐与标准 API 同域；是否另有专用路径请以控制台为准"),
        ),
    ),
    ProviderPreset(
        "minimax_global", "MiniMax Global", "minimax",
        aliases=("minimax global", "minimax.io"),
        source=SOURCE_CONFIRMED, docs="https://platform.minimax.io",
        plans=(
            Plan("标准 API", "https://api.minimax.io/v1"),
        ),
    ),
    ProviderPreset(
        "siliconflow", "硅基流动 SiliconFlow", "siliconflow",
        aliases=("siliconflow", "siliconcloud", "silicon", "硅基流动"),
        source=SOURCE_CONFIRMED, docs="https://cloud.siliconflow.cn",
        plans=(
            Plan("中国内地", "https://api.siliconflow.cn/v1", source=SOURCE_DOCS),
            Plan("国际", "https://api.siliconflow.com/v1"),
        ),
    ),
    ProviderPreset(
        "qiniu", "七牛云 AI 推理", "qiniu",
        aliases=("qiniu", "qnaigc", "七牛", "七牛云"),
        source=SOURCE_DOCS, docs="https://developer.qiniu.com/aitokenapi/13379/real-time-ai-interface-api",
        plans=(
            Plan("标准 API", "https://api.qnaigc.com/v1"),
            Plan("Dify 兼容入口", "https://openai.qiniu.com/v1",
                 note="七牛官方 dify-plugin 文档给出的默认 Endpoint"),
            Plan("中转 bypass", "https://api.qnaigc.com/bypass/openai/v1",
                 note="本机已有的中转接入方式", source=SOURCE_USER),
        ),
    ),
    ProviderPreset(
        "volces", "火山方舟 · 豆包", "doubao",
        aliases=("volces", "volcengine", "ark", "doubao", "豆包", "方舟", "火山", "字节"),
        source=SOURCE_USER, docs="https://console.volcengine.com/ark",
        plans=(
            Plan("标准 API", "https://ark.cn-beijing.volces.com/api/v3",
                 note="可填写已开通的模型 ID 或推理接入点 ID", source=SOURCE_DOCS),
            Plan("Coding Plan（OpenAI）", "https://ark.cn-beijing.volces.com/api/coding/v3", source=SOURCE_DOCS),
            Plan("Agent Plan", "https://ark.cn-beijing.volces.com/api/plan/v3",
                 note="使用 Agent Plan 专用 API Key", source=SOURCE_DOCS),
        ),
    ),
    ProviderPreset(
        "xiaomi", "小米 MIMO", "mimo",
        aliases=("mimo", "xiaomi", "小米"),
        source=SOURCE_USER, docs="https://api.xiaomimimo.com",
        plans=(
            Plan("标准 API", "https://api.xiaomimimo.com/v1"),
            Plan("Token Plan · 中国", "https://token-plan-cn.xiaomimimo.com/v1", source=SOURCE_USER),
        ),
    ),
    ProviderPreset(
        stepfun.PLAN_ID, "阶跃星辰 Step Plan", "stepfun",
        aliases=("stepfun", "step", "阶跃", "step plan", "stepplan"),
        source=SOURCE_DOCS, docs="https://platform.stepfun.com/docs/zh/step-plan/integrations/reasoning-api",
        plans=(Plan("Step Plan 套餐", stepfun.PLAN_URL, note="使用 Step Plan 专用密钥，保存后可切换三款模型。"),),
    ),
    ProviderPreset(
        "stepfun", "阶跃星辰 StepFun", "stepfun",
        aliases=("stepfun", "step", "阶跃"),
        source=SOURCE_DOCS, docs="https://platform.stepfun.com",
        plans=(Plan("标准 API", "https://api.stepfun.com/v1"),),
    ),
    ProviderPreset(
        "antling", "蚂蚁百灵 Ling", "ling",
        aliases=("ling", "百灵", "bailing", "tbox"),
        source=SOURCE_USER, docs="https://api.tbox.cn",
        plans=(
            Plan("标准 API", "https://api.tbox.cn/api/llm/v1"),
        ),
    ),
    # ── 海外 ──────────────────────────────────────────────
    ProviderPreset(
        "opencode-go", "OpenCode Go", "opencode",
        aliases=("opencode go", "opencode-go", "Go 订阅"),
        source=SOURCE_DOCS, docs="https://opencode.ai/docs/console/go/",
        plans=(Plan("Go 订阅 · OpenAI 兼容", opencode.GO + "/openai/v1"),
               Plan("Go 订阅 · Anthropic Messages", opencode.GO + "/anthropic/v1", wire="anthropic")),
    ),
    ProviderPreset(
        "opencode-zen", "OpenCode Zen", "opencode",
        aliases=("opencode zen", "opencode-zen", "OpenCode Console", "按量付费"),
        source=SOURCE_DOCS, docs="https://opencode.ai/docs/console/models/",
        plans=(Plan("按量付费 · OpenAI 兼容", opencode.ZEN + "/openai/v1"),
               Plan("按量付费 · Anthropic Messages", opencode.ZEN + "/anthropic/v1", wire="anthropic")),
    ),
    ProviderPreset(
        "openrouter", "OpenRouter", "openrouter",
        aliases=("openrouter", "模型路由", "模型聚合"),
        source=SOURCE_DOCS, docs="https://openrouter.ai/docs/quickstart",
        plans=(Plan("OpenAI 兼容", "https://openrouter.ai/api/v1"),),
    ),
    ProviderPreset(
        "mistral", "Mistral AI", "mistral",
        aliases=("mistral", "codestral"),
        source=SOURCE_DOCS, docs="https://docs.mistral.ai/api/endpoint/chat",
        plans=(Plan("标准 API", "https://api.mistral.ai/v1"),),
    ),
    ProviderPreset(
        "together", "Together AI", "together",
        aliases=("together", "together.ai", "together.xyz"),
        source=SOURCE_DOCS, docs="https://docs.together.ai/docs/quickstart",
        plans=(Plan("标准 API", "https://api.together.ai/v1"),),
    ),
    ProviderPreset(
        "anthropic", "Anthropic Claude", "claude",
        aliases=("anthropic", "claude"),
        source=SOURCE_USER, docs="https://console.anthropic.com",
        plans=(
            Plan("Messages API", "https://api.anthropic.com", wire="anthropic",
                 note="不吃 temperature / top_p，必须走服务端默认"),
        ),
    ),
    ProviderPreset(
        "openai", "OpenAI", "chatgpt",
        aliases=("openai", "chatgpt", "gpt"),
        source=SOURCE_USER, docs="https://platform.openai.com",
        plans=(
            Plan("标准 API", "https://api.openai.com/v1"),
            Plan("Responses API", "https://api.openai.com/v1/responses", source=SOURCE_USER),
        ),
    ),
    ProviderPreset(
        "google", "Google Gemini", "gemini",
        aliases=("google", "gemini", "googleai"),
        source=SOURCE_CONFIRMED, docs="https://aistudio.google.com",
        plans=(
            Plan("Google 原生 · generateContent",
                 "https://generativelanguage.googleapis.com", wire="google", source=SOURCE_DOCS),
            Plan("OpenAI 兼容端点",
                 "https://generativelanguage.googleapis.com/v1beta/openai",
                 source=SOURCE_DOCS),
        ),
    ),
    ProviderPreset(
        "xai", "xAI Grok", "grok",
        aliases=("xai", "grok"),
        source=SOURCE_CONFIRMED, docs="https://console.x.ai",
        plans=(
            Plan("标准 API", "https://api.x.ai/v1"),
        ),
    ),
    # ── 其他常见 ──────────────────────────────────────────
    ProviderPreset(
        "spark", "讯飞星火", "spark",
        aliases=("spark", "iflytek", "星火", "讯飞"),
        source=SOURCE_CONFIRMED, docs="https://console.xfyun.cn",
        plans=(
            Plan("OpenAI 兼容 HTTP 接口", "https://spark-api-open.xf-yun.com/v1",
                 note="旧版 WebSocket 协议 wss://spark-api.xf-yun.com/v4.0/chat "
                      "不是 OpenAI SDK 可用的 base URL"),
        ),
    ),
    ProviderPreset(
        "hunyuan", "腾讯混元", "hunyuan",
        aliases=("hunyuan", "混元", "tencent"),
        source=SOURCE_CONFIRMED, docs="https://cloud.tencent.com/product/hunyuan",
        plans=(
            Plan("OpenAI 兼容", "https://api.hunyuan.cloud.tencent.com/v1"),
        ),
    ),
    ProviderPreset(
        "sensenova", "商汤日日新 SenseNova", "sensenova",
        aliases=("sensenova", "日日新", "商汤", "sensechat"),
        source=SOURCE_CONFIRMED, docs="https://platform.sensenova.cn",
        plans=(
            Plan("Token 计划（推荐）", "https://token.sensenova.cn/v1"),
            Plan("标准兼容模式", "https://api.sensenova.cn/compatible-mode/v2"),
        ),
    ),
)

BY_KEY: dict[str, ProviderPreset] = {p.key: p for p in PRESETS}


def _origin(address: str):
    try:
        parts = urlsplit(address)
        host = parts.hostname
        port = parts.port
        if parts.scheme not in ("http", "https") or not host or parts.username is not None or parts.password is not None:
            return ""
        host = f"[{host}]" if ":" in host else host
        if port is not None and port != (443 if parts.scheme == "https" else 80):
            host += f":{port}"
        return f"{parts.scheme}://{host}"
    except ValueError:
        return ""


_ORIGINS = {_origin(plan.base_url): preset for preset in PRESETS for plan in preset.plans
            if _origin(plan.base_url) != opencode.ORIGIN and preset.key != stepfun.PLAN_ID}

# Additional public origins from Cherry Studio 2.1.8's bundled provider registry.
# These labels identify a configured route. They do not select a protocol or create a preset.
_EXTRA_PROVIDERS = {
    "https://api.deepinfra.com": ("DeepInfra", "deepinfra"),
    "https://api.replicate.com": ("Replicate", "replicate"),
    "https://models.github.ai": ("GitHub Models", "github"),
    "https://ai-gateway.vercel.sh": ("Vercel AI Gateway", "vercel"),
    "https://ai.burncloud.com": ("BurnCloud", "burncloud"),
    "https://aihubmix.com": ("AiHubMix", "aihubmix"),
    "https://api-inference.modelscope.cn": ("ModelScope", "modelscope"),
    "https://api.302.ai": ("302.AI", "ai302"),
    "https://api.aiionly.com": ("AIOnly", "ai-only"),
    "https://api.baichuan-ai.com": ("百川 Baichuan", "baichuan"),
    "https://api.cerebras.ai": ("Cerebras AI", "cerebras"),
    "https://api.fireworks.ai": ("Fireworks", "fireworks"),
    "https://api.githubcopilot.com": ("GitHub Copilot", "githubcopilot"),
    "https://api.groq.com": ("Groq", "groq"),
    "https://api.jina.ai": ("Jina", "jina"),
    "https://api.longcat.chat": ("LongCat", "longcat"),
    "https://api.moonshot.ai": ("Moonshot 国际", "kimi"),
    "https://api.ocoolai.com": ("ocoolAI", "ocoolai"),
    "https://api.perplexity.ai": ("Perplexity", "perplexity"),
    "https://api.poe.com": ("Poe", "poe"),
    "https://api.ppinfra.com": ("PPIO", "ppio"),
    "https://api.voyageai.com": ("Voyage AI", "voyage"),
    "https://api.z.ai": ("Z.ai", "glm"),
    "https://chatgpt.com": ("OpenAI · ChatGPT", "chatgpt"),
    "https://cli-chat-proxy.grok.com": ("Grok CLI", "grok"),
    "https://deepseek.alayanew.com": ("AlayaNew", "alayanew"),
    "https://developer.amd.com.cn": ("AMD GPU Cloud", "amdradeoncloud"),
    "https://integrate.api.nvidia.com": ("NVIDIA", "nvidia"),
    "https://maas-api.lanyun.net": ("LANYUN", "lanyun"),
    "https://open.cherryin.net": ("CherryIN", "cherrystudio"),
    "https://opencode.ai": ("OpenCode", "opencode"),
    "https://ph8.co": ("PH8", "ph8"),
    "https://qianfan.baidubce.com": ("百度千帆", "ernie"),
    "https://router.huggingface.co": ("Hugging Face", "huggingface"),
    "https://tokendance.space": ("TokenDance", "tokendance"),
    "https://tokenhub.tencentmaas.com": ("腾讯 TokenHub", "tencent"),
    "https://wishub-x1.ctyun.cn": ("天翼云息壤", "xirang"),
    "https://www.dmxapi.cn": ("DMXAPI", "dmxapi"),
    "https://www.sophnet.com": ("SophNet", "sophnet"),
}


@lru_cache(maxsize=128)
def _provider_icon(brand_key):
    from brand_marks import mark_path
    path = mark_path(brand_key, 32) if brand_key else None
    return path.as_uri() if path else ""


def route_identity(address: str, wire: str = "") -> dict:
    """Identify the access platform from the configured origin, independently of the model ID."""
    origin = _origin(address)
    preset = _ORIGINS.get(origin)
    if stepfun.is_plan(address):
        preset = BY_KEY[stepfun.PLAN_ID]
    if origin == opencode.ORIGIN:
        plan = opencode.plan_root(address)
        if plan:
            preset = BY_KEY["opencode-go" if plan == opencode.GO else "opencode-zen"]
    if preset is None:
        host = urlsplit(origin).netloc
        # Cloud deployments use a tenant or region under the platform's own DNS zone.
        if re.fullmatch(r"https://[a-z0-9-]+\.(?:openai\.azure\.com|services\.ai\.azure\.com)", origin):
            return {"providerKey": "azure:" + origin, "providerName": "Microsoft Azure",
                    "providerBrandKey": "azure", "planLabel": ""}
        if re.fullmatch(r"https://bedrock-runtime(?:-fips)?\.[a-z0-9-]+\.amazonaws\.com(?:\.cn)?", origin):
            return {"providerKey": "bedrock:" + origin, "providerName": "Amazon Bedrock",
                    "providerBrandKey": "bedrock", "planLabel": ""}
        name, brand = _EXTRA_PROVIDERS.get(origin, (host or "未知供应商", ""))
        return {"providerKey": "custom:" + origin, "providerName": name,
                "providerBrandKey": brand, "planLabel": ""}
    path = urlsplit(address).path.rstrip("/")
    matches = [plan for plan in preset.plans if _origin(plan.base_url) == origin
               and urlsplit(plan.base_url).path.rstrip("/") == path and (not wire or plan.wire == wire)]
    return {"providerKey": preset.key, "providerName": preset.name, "providerBrandKey": preset.brand,
            "planLabel": matches[0].label if len(matches) == 1 else ""}


# Provider namespaces and additional model families used by local gateways and media tools.
# Inference is presentation-only. Never use it to select a request endpoint or protocol.
_MODEL_NAMES = {
    "chatgpt": ("openai", "gpt", "chatgpt", "dall-e", "sora", "whisper", "text-embedding-3"),
    "claude": ("anthropic", "claude"), "gemini": ("google", "gemini", "gemma", "imagen", "veo"),
    "deepseek": ("deepseek", "deepseek-ai"), "qwen": ("qwen", "qwq", "qvq", "wan", "wanx", "wan-ai", "alibaba"),
    "glm": ("zhipu", "zhipuai", "z-ai", "thudm", "glm", "chatglm"),
    "kimi": ("moonshotai", "moonshot", "kimi"), "mimo": ("xiaomimimo", "xiaomi", "mimo"),
    "doubao": ("doubao", "bytedance", "bytedance-seed", "seedream", "seedance", "seededit"),
    "grok": ("xai", "x-ai", "grok"), "ling": ("inclusionai", "bailing", "ling", "ring"),
    "muse": ("meta", "meta-llama", "llama", "muse"), "minimax": ("minimax", "minimaxai", "hailuo"),
    "mistral": ("mistralai", "mistral", "ministral", "mixtral", "codestral", "devstral", "pixtral", "magistral", "voxtral"),
    "spark": ("iflytek", "spark"), "hunyuan": ("tencent", "hunyuan"),
    "ernie": ("baidu", "ernie"), "sensenova": ("sensenova", "sensechat"),
    "stepfun": ("stepfun", "step"), "baichuan": ("baichuan", "baichuan-inc"), "longcat": ("longcat",),
    "bfl": ("black-forest-labs", "flux"), "cohere": ("cohere", "cohereforai", "command-r", "command-a", "aya"),
    "stability": ("stabilityai", "stable-diffusion", "stable-video-diffusion", "sdxl"),
    "perplexity": ("perplexity", "sonar"), "jina": ("jina", "jinaai"), "voyage": ("voyage", "voyageai"),
    "ai21": ("ai21", "ai21labs", "jamba"), "kling": ("kling",), "ideogram": ("ideogram",),
    "luma": ("luma", "ray-2"), "runway": ("runway",), "pixverse": ("pixverse",), "vidu": ("vidu",),
    "baai": ("baai", "bge"), "nvidia": ("nvidia", "nemotron"),
}
_MODEL_BRAND_LABELS = {brand: label for label, brand in _EXTRA_PROVIDERS.values() if brand}
_MODEL_BRAND_LABELS.update({"bfl": "Black Forest Labs", "cohere": "Cohere", "stability": "Stability AI",
                            "ai21": "AI21 Labs", "kling": "可灵", "ideogram": "Ideogram", "luma": "Luma AI",
                            "runway": "Runway", "pixverse": "PixVerse", "vidu": "Vidu", "baai": "BAAI"})
_MODEL_ALIASES = {alias: brand for brand, aliases in _MODEL_NAMES.items() for alias in aliases}
_MODEL_PREFIX = re.compile(
    r"^(" + "|".join(map(re.escape, sorted(_MODEL_ALIASES, key=len, reverse=True))) + r")(?=$|[-.:\d])")
_MANUFACTURER_MARKS = {"openai": "chatgpt", "anthropic": "claude", "bailian": "qwen",
                       "volcengine": "doubao", "zhipu": "glm"}


def _model_brand(model):
    from revon.model_kinds import manufacturer_for_model, normalise_model_name
    value = str(model or "").strip()
    if not value or "://" in value:
        return ""
    name = normalise_model_name(value).partition(":")[0]
    manufacturer = manufacturer_for_model(name)
    if manufacturer:
        return _MANUFACTURER_MARKS.get(manufacturer, manufacturer)
    match = _MODEL_PREFIX.match(name)
    if match:
        return _MODEL_ALIASES[match[1]]
    owner, slash, _ = value.lower().partition("/")
    return _MODEL_ALIASES.get(owner, "") if slash and name else ""


def model_icon_url(model, address=""):
    """Local display mark for a model. A known access platform takes precedence over its model family."""
    if not str(model or "").strip():
        return ""
    return _display_icon(model, route_identity(address))


def _display_icon(model, identity):
    return _provider_icon(identity["providerBrandKey"] or _model_brand(model))


def model_choice_labels(endpoints):
    """Presentation for (provider row, upstream model) pairs; row IDs stay private to selection."""
    from revon.provider_requests import safe_url

    providers = {pair: route_identity(safe_url(url)) for pair, url in endpoints.items()}
    model_counts = Counter(model for _, model in providers)
    provider_counts = Counter((pair[1], identity["providerName"]) for pair, identity in providers.items())
    seen = Counter()
    choices = {}
    for pair, identity in providers.items():
        provider = identity["providerName"]
        model = pair[1]
        group = (model, provider)
        if provider_counts[group] > 1:
            seen[group] += 1
            provider = f"{provider} ({seen[group]})"
        choices[pair] = dict(model=model, provider=provider, providerIcon=_display_icon(model, identity),
                             label=f"{model} · {provider}" if model_counts[model] > 1 else model)
    return choices


def route_fields(config: dict) -> dict:
    """Safe list and card fields shared by the workspace and model settings."""
    from brand_marks import BY_KEY as brands
    from revon.openai_responses import uses_responses
    from revon.provider_requests import safe_url
    from revon.secrets import redact

    wire = str(config.get("wire") or "openai")
    model = str(config.get("model") or "")
    address = safe_url(config.get("baseURL"))
    identity = route_identity(address, wire)
    model_key = _model_brand(model)
    brand = brands.get(model_key)
    model_label = brand.label if brand else _MODEL_BRAND_LABELS.get(model_key, "")
    protocol = {"openai": "OpenAI 兼容", "anthropic": "Anthropic Messages",
                "google": "Google 原生 · generateContent"}.get(wire, "未知协议")
    transport = SimpleNamespace(base_url=address, wire=wire, adapt=bool(config.get("adapt", True)))
    if uses_responses({"model": model}, transport):
        protocol = "OpenAI Responses"
    note = config.get("providerLabel")
    return {**identity, "providerIcon": _provider_icon(identity["providerBrandKey"]),
            "modelIcon": _display_icon(model, identity),
            "modelBrand": model_label, "protocolLabel": protocol,
            "displayBaseURL": address, "providerLabel": redact(note) if isinstance(note, str) else ""}


def all_plans() -> list[tuple[ProviderPreset, Plan]]:
    """拉平成 (供应商, 套餐) 列表，供界面逐行展示。"""
    out: list[tuple[ProviderPreset, Plan]] = []
    for preset in PRESETS:
        for plan in preset.plans:
            out.append((preset, plan))
    return out


def config_snippet(preset: ProviderPreset, plan: Plan,
                   model: str = "") -> str:
    """生成可以直接粘进「整理并预览」的配置片段。

    只带 baseURL / wire / model，**不带任何密钥**——密钥由用户自己填或走密钥面板。
    """
    if not plan.usable:
        raise ValueError("该接入方式本框架不可用，不应生成模板")
    lines = [
        f"# 供应商：{preset.name} · {plan.label}",
        f"baseURL: {plan.base_url}",
        f"wire: {plan.wire}",
    ]
    if plan.note:
        lines.append(f"# 备注：{plan.note}")
    source = plan.effective_source(preset)
    if source == SOURCE_UNVERIFIED:
        lines.append("# 注意：该地址未经核实，若报错请以官网控制台为准")
    elif source == SOURCE_CONFIRMED:
        lines.append("# 地址已由使用者确认")
    lines.append("model: " + (model or ""))
    lines.append("apiKey: ")
    return "\n".join(lines)


def find(query: str) -> list[ProviderPreset]:
    """按名称/别名/端点模糊匹配，供搜索框用。"""
    q = str(query or "").strip().lower()
    if not q:
        return list(PRESETS)
    hits = []
    for preset in PRESETS:
        haystack = " ".join((preset.name, preset.key) + preset.aliases
                            + tuple(p.base_url for p in preset.plans)).lower()
        if q in haystack:
            hits.append(preset)
    return hits
