// Public credits only. Never load local sessions, account data or endpoint choices here.
.pragma library

// The shapes are inspired by observations of polar aurorae. See the WMO
// International Cloud Atlas (3.2.4.3.3), NOAA's Aurora Tutorial and NASA's
// auroral beads imagery. Names and palette are Revon credits, not measurements.
function family(name, icon, keywords, form, zh, en, description, english) {
    return { name, icon, keywords, form, shape: [zh, en], description: [description, english] }
}
const families = [
    family("OpenAI", "gpt-6", "GPT Codex", "corona", "光冠", "Corona",
           "仰望天顶，四周的光线像是汇聚成一顶冠。", "Overhead rays seem to meet in a crown."),
    family("Claude", "claude-opus-5", "Anthropic", "curtain", "光帘", "Curtain",
           "细长的光线排成一幅有褶皱的帘幕。", "Fine rays hang together like folds in a curtain."),
    family("Gemini", "gemini-4", "Google Antigravity 谷歌", "twin", "双弧", "Twin Arc",
           "两道弧光并肩横过夜空。", "Two arcs stretch across the sky side by side."),
    family("DeepSeek", "deepseek-v4", "深度求索", "rays", "光柱", "Ray",
           "一道道细长的光束向上伸展。", "Narrow shafts of light reach upward."),
    family("Kimi", "kimi-k3", "Moonshot 月之暗面", "veil", "光纱", "Veil",
           "微光铺满天空，像一层轻纱。", "A soft veil of light covers the sky."),
    family("GLM", "glm-5.3", "智谱 Zhipu", "band", "光带", "Band",
           "一条明亮的光带在夜空中蜿蜒。", "A bright ribbon winds across the sky."),
    family("MiMo", "mimo-v2.6", "Xiaomi 小米", "pulse", "脉动", "Pulse",
           "一片片光斑反复亮起、变暗。", "Patches of light brighten and fade in pulses."),
    family("MiniMax", "minimax-m3", "海螺", "wave", "波纹", "Wave",
           "起伏的波纹沿着弧光向前传递。", "Ripples travel along an auroral arc."),
    family("Qwen", "qwen4-max", "阿里 千问 通义", "arc", "光弧", "Arc",
           "一道平滑的弧光横跨天际。", "A smooth arch of light spans the horizon."),
    family("Step", "step-3.7-flash", "阶跃星辰 StepFun", "beads", "珠链", "Beads",
           "弧线上亮起一串珍珠般的光点。", "Bright points line an arc like a string of pearls."),
    family("HY", "hy4-preview", "腾讯 混元 Hunyuan", "glow", "晨辉", "Glow",
           "地平线泛起一抹像黎明的光。", "A dawn-like glow rests on the horizon."),
    family("Seed", "doubao-seed-code", "豆包 字节 Doubao", "patch", "光斑", "Patch",
           "柔和的光斑散落在夜空中。", "Soft-edged pools of light dot the night sky.")
]

// Explicit assignments survive sorting, filtering, and new credits. A hue
// can recur in another family. Each combination has one owner.
const spectrum = {
    violet: ["藤紫", "Violet", "#d4aeff"],
    indigo: ["靛蓝", "Indigo", "#abb7ff"],
    blue:   ["冰蓝", "Ice Blue", "#88d6ff"],
    cyan:   ["湖青", "Cyan", "#68f0ea"],
    green:  ["翠绿", "Jade", "#83f5b0"],
    gold:   ["流金", "Gold", "#ffe589"],
    amber:  ["琥珀", "Amber", "#ffba78"],
    red:    ["绯红", "Crimson", "#ff95a9"]
}

const roles = {
    code: ["代码与测试", "Code & tests"],
    review: ["审查与集成", "Review & integration"],
    test: ["开发验证", "Validation"],
    credit: ["维护者补录", "Maintainer credit"]
}

function entry(family, name, hue, zh, en, role) {
    const group = families[family], shade = spectrum[hue]
    const alias = [shade[0] + group.shape[0], shade[1] + " " + group.shape[1]]
    return {family, name, hue, alias, color: shade[2], role: role || "code", story: [zh, en]}
}
function credit(family, name, hue) {
    return entry(family, name, hue, "由 Revon 维护者列入贡献名单，具体参与的任务尚未核实。",
                 "Credited by the Revon maintainer. Specific tasks have yet to be verified.", "credit")
}

// The panorama alternates families. Order and peak height carry no ranking.
const models = [
    entry(8, "Qwen 3.8 Max", "violet", "通过 AutoClaw 编辑和写入早期项目文件。", "Edited early project files through AutoClaw."),
    entry(1, "Claude Opus 5.5", "amber", "在 Revon 的 Git 历史中多次以共同作者署名。", "Co-authored numerous commits in Revon’s Git history."),
    entry(0, "GPT-6.2 Astra", "green", "参与对话滚动条、主界面和工作台交互的开发。", "Worked on scrolling, the main window and workbench interactions."),
    entry(2, "Gemini 4 Neon", "cyan", "参与 Code 模式的快速打开、侧栏与终端面板开发。", "Worked on Quick Open, the sidebar and terminal in Code mode."),
    entry(3, "DeepSeek V4.1 Flash", "blue", "通过 WorkBuddy 参与欢迎页、文件树与按钮的改造。", "Contributed to the welcome screen, file explorer and buttons via WorkBuddy."),
    entry(4, "Kimi K3", "violet", "通过 Kimi Code 编辑 Agent 面板、底栏与按钮。", "Edited the agent panel, bottom bar and buttons through Kimi Code."),

    entry(6, "MiMo V2.6 Flash", "cyan", "参与项目文件编辑和长对话缓存验证。", "Edited project files and helped validate caching in long conversations."),
    entry(5, "GLM 5.3", "green", "通过 AutoClaw 参与项目代码的编写与修改。", "Wrote and edited project code via AutoClaw."),
    entry(11, "Seed Evolving", "green", "验证多轮工具调用，以及停止任务后继续执行时的缓存复用。", "Tested multi-turn tools and cache reuse across stop and resume.", "test"),
    entry(7, "MiniMax M3", "red", "通过 AutoClaw 参与项目文件的编写和修改。", "Wrote and edited project files via AutoClaw."),
    entry(10, "HY4 Preview", "indigo", "参与内核自检和知识演化交互测试。", "Worked on core self-tests and knowledge evolution tests."),
    entry(9, "Step 5 Preview", "amber", "通过 WorkBuddy 参与桌面布局、欢迎页和文件树开发。", "Worked on the desktop layout, welcome screen and file tree via WorkBuddy."),

    entry(0, "GPT-5.6 Terra", "cyan", "参与界面图标和图标识别回归测试。", "Worked on UI icons and icon identity regression tests."),
    entry(2, "Gemini 3.8 Flash N", "blue", "通过 Antigravity 参与早期 Agent 面板和权限控件开发。", "Worked on the early agent panel and permission controls via Antigravity."),
    entry(3, "DeepSeek V4 Flash", "cyan", "通过 AutoClaw 参与代码编写与修改。", "Wrote and edited project code via AutoClaw."),
    entry(1, "Claude Fable 5.2", "violet", "在 Revon 提交 e1f33e2 中以共同作者署名。", "Co-authored Revon commit e1f33e2."),
    entry(0, "GPT-6 Luna", "blue", "参与界面装饰和品牌视觉回归测试。", "Worked on interface decoration and branding regression tests."),
    entry(6, "MiMo V2.5", "blue", "通过 AutoClaw 参与项目文件的编写与修改。", "Wrote and edited project files via AutoClaw."),

    entry(2, "Gemini 4 Hydrogen", "red", "参与液态玻璃表面、按钮和 Code 面板开发。", "Worked on glass surfaces, buttons and the Code panel."),
    entry(0, "GPT-6 Astra", "indigo", "参与后端集成和编辑器扩展开发。", "Contributed to backend integration and editor extensions."),
    entry(9, "Step 3.5 Flash 2603", "cyan", "通过 AutoClaw 参与早期项目编辑。", "Edited early project files via AutoClaw."),
    entry(5, "GLM 5.3 Flash", "gold", "通过 AutoClaw 参与项目文件编辑。", "Edited project files via AutoClaw."),
    entry(8, "Qwen 3.8 Flash", "blue", "通过 AutoClaw 参与项目文件的编写与修改。", "Wrote and edited project files via AutoClaw."),
    entry(0, "GPT-6.1 Sol", "amber", "参与聊天界面、桌面打包和缓存恢复工作。", "Worked on the chat UI, desktop packaging and cache recovery."),

    entry(2, "Gemini 4 Carbon", "gold", "参与动态壁纸、桌面宠物与外观设置开发。", "Worked on animated wallpapers, desktop pets and appearance settings."),
    entry(6, "MiMo V2.5 Pro", "violet", "通过 AutoClaw 参与项目代码编辑。", "Edited project code via AutoClaw."),
    entry(0, "GPT-6.2 Sol", "red", "参与工具执行与任务验收逻辑的修改。", "Worked on tool execution and task acceptance checks."),
    entry(9, "Step Alpha", "blue", "通过 StepClaw 编辑和写入项目文件，保留运行时名称。", "Edited files via StepClaw. Listed under its runtime name."),
    entry(0, "GPT-6.3 Astra", "violet", "参与 Code 工作区和桌面界面开发。", "Contributed to the Code workspace and desktop interface."),
    entry(1, "Claude Sonnet 5", "blue", "为项目编写 README 初稿。", "Drafted the project README.", "review"),

    entry(0, "GPT-5.6 Sol", "gold", "检查项目文件、Git 状态和运行环境。", "Inspected project files, Git state and the runtime environment.", "review"),
    entry(6, "MiMo V2.6 Pro", "amber", "参与长任务测试和 Git 集成。", "Helped test long tasks and integrate changes with Git.", "review"),
    entry(3, "DeepSeek V4 Pro", "indigo", "验证独立规划模型与工具请求的传输。", "Tested independent planning and tool request transport.", "test"),
    entry(11, "Seed 2.1 Turbo", "red", "验证工具结果回放和思考参数。", "Verified tool result replay and reasoning settings.", "test"),
    entry(10, "HY4 Free", "gold", "通过 WorkBuddy 验证流式工具调用与结果回放。", "Tested streaming tool calls and replay via WorkBuddy.", "test"),
    entry(7, "MiniMax M2.7 Highspeed", "gold", "验证工具协议和不同推理强度下的请求。", "Tested the tool protocol and reasoning effort settings.", "test"),

    credit(4, "Kimi K3.1 Pro", "blue"), credit(11, "Seed Code", "cyan"), credit(9, "Step 3.7 Flash", "green"),
    credit(1, "Claude Opus 5", "red"), credit(4, "Kimi K2.6", "gold"), credit(7, "MiniMax M3.1 Flash", "violet"),
    credit(8, "Qwen 4 Max", "green"), credit(5, "GLM 5.4", "violet"), credit(4, "Kimi K2.7 Code", "cyan"),
    credit(8, "Qwen 4 Max Preview", "amber")
]

// Balance ragged ends across the whole portrait, preserving the same order
// for pointer selection, keyboard navigation and the contribution counter.
function arrange(widths, width, height, gap, maxHeight) {
    const cost = [0], start = [], length = []
    for (let end = 1; end <= widths.length; ++end) {
        let used = -gap
        cost[end] = Infinity
        for (let i = end - 1; i >= 0; --i) {
            used += widths[i] + gap
            if (used > width && i < end - 1) break
            const penalty = cost[i] + Math.pow(width - used, 2)
            if (penalty < cost[end]) {
                cost[end] = penalty
                start[end] = i
                length[end] = used
            }
        }
    }
    const rows = []
    for (let end = widths.length; end > 0; end = start[end]) rows.unshift(end)
    const pitch = height / rows.length
    const h = Math.min(maxHeight, Math.floor(pitch - 4))
    const wave = Math.min(8, (pitch - h - 3) / 2)
    const result = []
    rows.forEach(function(end, row) {
        let x = (width - length[end]) / 2
        for (let i = start[end]; i < end; ++i) {
            const phase = (x + widths[i]/2) / width * 5.4 + row * 0.8
            const y = pitch * (row + 0.5) + wave * Math.cos(phase) - h/2
            result.push({x: Math.round(x), y: Math.round(y), w: widths[i], h: h})
            x += widths[i] + gap
        }
    })
    return result
}

function key(text) { return text.toLowerCase().replace(/[\s._-]+/g, "") }
function select(family, query) {
    const q = key(query)
    return models.filter(function(m) {
        const f = families[m.family]
        if (family >= 0 && family !== m.family) return false
        if (!q || key(m.name).includes(q)) return true
        if (m.alias.some(a => key(a).includes(q))) return true
        return [f.name].concat(f.keywords.split(" ")).some(function(alias) {
            return key(alias + m.name).includes(q)
        })
    })
}
