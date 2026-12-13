// Public credits only. Never load local sessions, account data or endpoint choices here.
.pragma library

// A representative model ID resolves the same local artwork as the model picker.
const families = [
    ["OpenAI", "gpt-6", "GPT Codex"],
    ["Claude", "claude-opus-5", "Anthropic"],
    ["Gemini", "gemini-4", "Google Antigravity 谷歌"],
    ["DeepSeek", "deepseek-v4", "深度求索"],
    ["Kimi", "kimi-k3", "Moonshot 月之暗面"],
    ["GLM", "glm-5.3", "智谱 Zhipu"],
    ["MiMo", "mimo-v2.6", "Xiaomi 小米"],
    ["MiniMax", "minimax-m3", "海螺"],
    ["Qwen", "qwen4-max", "阿里 千问 通义"],
    ["Step", "step-3.7-flash", "阶跃星辰 StepFun"],
    ["HY", "hy4-preview", "腾讯 混元 Hunyuan"],
    ["Seed", "doubao-seed-code", "豆包 字节 Doubao"]
]

const roles = {
    code: ["代码与测试", "Code & tests"],
    review: ["审查与集成", "Review & integration"],
    test: ["开发验证", "Validation"],
    credit: ["维护者补录", "Maintainer credit"]
}

function entry(family, name, zh, en, role) {
    return { family: family, name: name, role: role || "code", story: [zh, en] }
}
function credit(family, name) {
    return entry(family, name, "由 Revon 维护者列入贡献名单，具体参与的任务尚未核实。",
                 "Credited by the Revon maintainer. Specific tasks have yet to be verified.", "credit")
}

// The panorama alternates families. Order and peak height carry no ranking.
const models = [
    entry(8, "Qwen 3.8 Max", "通过 AutoClaw 编辑和写入早期项目文件。", "Edited early project files through AutoClaw."),
    entry(1, "Claude Opus 5.5", "在 Revon 的 Git 历史中多次以共同作者署名。", "Co-authored numerous commits in Revon’s Git history."),
    entry(0, "GPT-6.2 Astra", "参与对话滚动条、主界面和工作台交互的开发。", "Worked on scrolling, the main window and workbench interactions."),
    entry(2, "Gemini 4 Neon", "参与 Code 模式的快速打开、侧栏与终端面板开发。", "Worked on Quick Open, the sidebar and terminal in Code mode."),
    entry(3, "DeepSeek V4.1 Flash", "通过 WorkBuddy 参与欢迎页、文件树与按钮的改造。", "Contributed to the welcome screen, file explorer and buttons via WorkBuddy."),
    entry(4, "Kimi K3", "通过 Kimi Code 编辑 Agent 面板、底栏与按钮。", "Edited the agent panel, bottom bar and buttons through Kimi Code."),

    entry(6, "MiMo V2.6 Flash", "参与项目文件编辑和长对话缓存验证。", "Edited project files and helped validate caching in long conversations."),
    entry(5, "GLM 5.3", "通过 AutoClaw 参与项目代码的编写与修改。", "Wrote and edited project code via AutoClaw."),
    entry(11, "Seed Evolving", "验证多轮工具调用，以及停止任务后继续执行时的缓存复用。", "Tested multi-turn tools and cache reuse across stop and resume.", "test"),
    entry(7, "MiniMax M3", "通过 AutoClaw 参与项目文件的编写和修改。", "Wrote and edited project files via AutoClaw."),
    entry(10, "HY4 Preview", "参与内核自检和知识演化交互测试。", "Worked on core self-tests and knowledge evolution tests."),
    entry(9, "Step 5 Preview", "通过 WorkBuddy 参与桌面布局、欢迎页和文件树开发。", "Worked on the desktop layout, welcome screen and file tree via WorkBuddy."),

    entry(0, "GPT-5.6 Terra", "参与界面图标和图标识别回归测试。", "Worked on UI icons and icon identity regression tests."),
    entry(2, "Gemini 3.8 Flash N", "通过 Antigravity 参与早期 Agent 面板和权限控件开发。", "Worked on the early agent panel and permission controls via Antigravity."),
    entry(3, "DeepSeek V4 Flash", "通过 AutoClaw 参与代码编写与修改。", "Wrote and edited project code via AutoClaw."),
    entry(1, "Claude Fable 5.2", "在 Revon 提交 e1f33e2 中以共同作者署名。", "Co-authored Revon commit e1f33e2."),
    entry(0, "GPT-6 Luna", "参与界面装饰和品牌视觉回归测试。", "Worked on interface decoration and branding regression tests."),
    entry(6, "MiMo V2.5", "通过 AutoClaw 参与项目文件的编写与修改。", "Wrote and edited project files via AutoClaw."),

    entry(2, "Gemini 4 Hydrogen", "参与液态玻璃表面、按钮和 Code 面板开发。", "Worked on glass surfaces, buttons and the Code panel."),
    entry(0, "GPT-6 Astra", "参与后端集成和编辑器扩展开发。", "Contributed to backend integration and editor extensions."),
    entry(9, "Step 3.5 Flash 2603", "通过 AutoClaw 参与早期项目编辑。", "Edited early project files via AutoClaw."),
    entry(5, "GLM 5.3 Flash", "通过 AutoClaw 参与项目文件编辑。", "Edited project files via AutoClaw."),
    entry(8, "Qwen 3.8 Flash", "通过 AutoClaw 参与项目文件的编写与修改。", "Wrote and edited project files via AutoClaw."),
    entry(0, "GPT-6.1 Sol", "参与聊天界面、桌面打包和缓存恢复工作。", "Worked on the chat UI, desktop packaging and cache recovery."),

    entry(2, "Gemini 4 Carbon", "参与动态壁纸、桌面宠物与外观设置开发。", "Worked on animated wallpapers, desktop pets and appearance settings."),
    entry(6, "MiMo V2.5 Pro", "通过 AutoClaw 参与项目代码编辑。", "Edited project code via AutoClaw."),
    entry(0, "GPT-6.2 Sol", "参与工具执行与任务验收逻辑的修改。", "Worked on tool execution and task acceptance checks."),
    entry(9, "Step Alpha", "通过 StepClaw 编辑和写入项目文件，保留运行时名称。", "Edited files via StepClaw. Listed under its runtime name."),
    entry(0, "GPT-6.3 Astra", "参与 Code 工作区和桌面界面开发。", "Contributed to the Code workspace and desktop interface."),
    entry(1, "Claude Sonnet 5", "为项目编写 README 初稿。", "Drafted the project README.", "review"),

    entry(0, "GPT-5.6 Sol", "检查项目文件、Git 状态和运行环境。", "Inspected project files, Git state and the runtime environment.", "review"),
    entry(6, "MiMo V2.6 Pro", "参与长任务测试和 Git 集成。", "Helped test long tasks and integrate changes with Git.", "review"),
    entry(3, "DeepSeek V4 Pro", "验证独立规划模型与工具请求的传输。", "Tested independent planning and tool request transport.", "test"),
    entry(11, "Seed 2.1 Turbo", "验证工具结果回放和思考参数。", "Verified tool result replay and reasoning settings.", "test"),
    entry(10, "HY4 Free", "通过 WorkBuddy 验证流式工具调用与结果回放。", "Tested streaming tool calls and replay via WorkBuddy.", "test"),
    entry(7, "MiniMax M2.7 Highspeed", "验证工具协议和不同推理强度下的请求。", "Tested the tool protocol and reasoning effort settings.", "test"),

    credit(4, "Kimi K3.1 Pro"), credit(11, "Seed Code"), credit(9, "Step 3.7 Flash"),
    credit(1, "Claude Opus 5"), credit(4, "Kimi K2.6"), credit(7, "MiniMax M3.1 Flash"),
    credit(8, "Qwen 4 Max"), credit(5, "GLM 5.4"), credit(4, "Kimi K2.7 Code"),
    credit(8, "Qwen 4 Max Preview")
]

function key(text) { return text.toLowerCase().replace(/[\s._-]+/g, "") }
function select(family, query) {
    const q = key(query)
    return models.filter(function(m) {
        const f = families[m.family]
        if (family >= 0 && family !== m.family) return false
        if (!q || key(m.name).includes(q)) return true
        return [f[0]].concat(f[2].split(" ")).some(function(alias) {
            return key(alias + m.name).includes(q)
        })
    })
}
