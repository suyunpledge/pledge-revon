# revon-gui 桌面应用打包

把 `revon-gui` 从「一个 Python 文件」打成可双击运行的 Windows 桌面应用（单文件 exe，无控制台窗口）。

## 快速构建

```powershell
# 在 revon-gui/ 目录下
powershell -NoProfile -ExecutionPolicy Bypass -File desktop\build-desktop.ps1
```

产物：`desktop/dist/revon-desktop.exe`（约 11.8 MB，内置 Python 运行时 + tkinter + 品牌资源）。

## 依赖（仅构建期）

| 组件 | 用途 |
|---|---|
| Python 3.10+ | 构建环境（**必须带 tkinter**，即官方安装版，不是内嵌版） |
| PyInstaller ≥ 6 | 打包 |
| Pillow | 生成图标与界面标志（`make_icon.py`） |

运行期不需要 Python 外的任何依赖——exe 自带解释器与 tkinter。

## 文件说明

| 文件 | 作用 |
|---|---|
| `revon-logo.png` | **磁贴母版**：极光狐圆角磁贴（含夜空背景，磁贴外透明） |
| `revon-mark.png` | **主体母版**：只有狐狸、透明底，供界面内标志使用 |
| `make_icon.py` | 从两个母版生成 `revon.ico`、VS Code 扩展图标和 `../assets/revon-logo-*.png` |
| `revon-desktop.spec` | PyInstaller 配方：单文件、无控制台、内嵌 `assets/*.png`、排除用不到的重型包 |
| `build-desktop.ps1` | 一键构建（探测构建 Python → 生成图标/资源 → 打包 → SHA256 → 冒烟启动） |
| `build-source-launcher.ps1` | 构建源码启动器 `dist/revon-desktop.exe`（每次启动都加载当前源码） |
| `install-shell-integration.ps1` | 注册到资源管理器：「打开方式」、文件夹右键「用 Revon 打开」、桌面快捷方式 |
| `revon.ico` | 已生成的应用图标 |

## 换标志怎么做

1. 跑 `python desktop/make_icon.py <新原图>`：原图是画好的圆角磁贴，放在纯黑底上
   - 先抠掉磁贴外的黑底，存为 `revon-logo.png`
   - 再抠出只有主体的透明图，存为 `revon-mark.png`（这一步需要 numpy + opencv-python）
2. 跑 `REVON_BRAND_ONLY=1 python desktop/make_ui_assets.py`，重建界面里的 brand-mark / brand-hero
3. 重建启动器 `desktop\build-source-launcher.ps1`，再跑 `desktop\install-shell-integration.ps1` 刷新桌面图标

两张母版用在不同地方：
- **完整磁贴**：桌面快捷方式、任务栏、exe（`revon.ico`，7 档尺寸 16→256），以及 VS Code 扩展的商店图标
- **透明主体**：界面里的标志 `assets/revon-logo-{52,78,104}.png`、`assets/ui/brand-mark-*` 和 `brand-hero-*`

只想按现有磁贴重抠主体时，跑 `python desktop/make_icon.py --recut`。

## 资源管理器集成（打开方式 / 文件夹右键）

```powershell
powershell -ExecutionPolicy Bypass -File desktop\install-shell-integration.ps1
```

- 写在当前用户下（HKCU），不需要管理员权限；加 `-Uninstall` 可以撤销
- 常见代码和文本文件的「打开方式」里会出现 **Revon**；文件夹右键（以及文件夹空白处右键）会出现「用 Revon 打开」
- 打开文件时，Coding 先切换到该文件所在的 Git 仓库根目录（不在仓库里就用它所在的文件夹），再打开这个文件
  - 未开启开发者模式时，文件改在「文件与项目」里打开
  - Revon 已经在运行时，文件交给已打开的窗口，不会再开一个
- 资源管理器按路径缓存图标，所以脚本把图标复制成带哈希的文件（`%LOCALAPPDATA%\Revon\icons\revon-<hash>.ico`）。换图标后重跑一次脚本，桌面就会显示新图标

## gateway 的启动与自愈（打开即用，无需手动点）

跟 AutoClaw 一致：**窗口一打开，gateway 自动启动**，不需要用户决定要不要开。

| 行为 | 说明 |
|---|---|
| 打开即自启 | 窗口建好后约 0.4s 自动拉起（等 UI 就绪，不抢启动时间） |
| 崩溃自动拉起 | gateway 意外退出 → 自动重启，退避 2/4/8/16/30 秒；60 秒内最多 5 次，超限暂停并提示（防重启风暴） |
| 手动停不复活 | 右键菜单「停止 gateway」后不再自动拉起，直到再次点「启动」 |
| 关窗即清理 | 关闭窗口会连带结束 gateway **及其子进程**（`taskkill /T /F`），不留占端口的僵尸 |
| 僵尸自清 | 若端口被上次遗留的本程序 gateway 占着，启动前会识别并清掉（只认命令行含 `run.py` + `gateway` 的进程，不误杀别的服务） |

按钮语义：主按钮 = **确保在运行**（在线时显示「⟳ 重启」，离线时「▶ 启动」）；
停止放在**右键菜单**里。状态灯另有三态：「启动中」「在线 (端口)」「重启中(Ns)」。

不想自动启动时可以设环境变量：`REVON_NO_AUTOSTART=1`（测试与特殊场景用）。

> 需要机器上装有 Python 3.10+：gateway 是 `python run.py gateway` 子进程，
> 必须靠真实解释器跑（打包的 exe 只负责 GUI）。

## 打包后与「Python 运行」的差异（已在代码里处理）

1. **找 revon 仓库**：exe 旁边没有 `run.py`，探测顺序为 `REVON_REPO` 环境变量 →
   exe 同目录记住的路径（`revon-desktop.json`）→ exe 同级与上层 → 用户目录下的
   `pledge-revon` / `revon` → `.openclaw/tmp` 副本。在 GUI 里点「选择 revon 目录」
   后会把选择**写进 `revon-desktop.json` 记住**，下次免选。

2. **找解释器跑 `run.py`**：打包后 `sys.executable` 是 GUI 自己（直接拿去跑
   `run.py gateway` 会又弹一个 GUI）。所以用 `_python_exe()`：`REVON_PYTHON` 环境变量 →
   用户安装目录的 Python3*（`%LOCALAPPDATA%\Programs\Python`、`C:\Python3*`）→ PATH。
   **桌面版需要机器上装有 Python**（revon 是 Python 框架，跑 `run.py` 必须有解释器）。

3. **资源定位**：界面标志在 `_MEIPASS/assets`（打包态）或 `revon-gui/assets`（源码态），
   由 `_asset_path()` / `load_brand_logo()` 统一处理。运行期只用 `tk.PhotoImage`，
   **不依赖 Pillow**（尺寸靠预生成的整数倍 + subsample/zoom）。

4. **配置落点**：`revon-desktop.json` 优先写在 exe 同目录；目录不可写时退到 `~/.revon/`。

## 自检

```powershell
# 环境与资源诊断（打包态最容易漏的就是这里）
revon-desktop.exe --diagnose        # 生成 exe 旁的 revon-diagnose.json
python revon-gui\revon_gui_v2.py --diagnose   # 源码态同样可用
```

诊断输出含 `python_exe` / `run_py` / `brand_logo` / `brand_logo_ok` / `brand_logo_px`，
可用来判断「解释器是否找对、仓库是否找到、品牌资源是否打进去了」。

GUI 回归测试（临时用户目录，不读取真实密钥、不请求模型）：

```powershell
python run_offline_checks.py
python run_offline_checks.py test_ui_ergonomics
```

## 2026-10-02 图标与表情修正

- 保留 revon 主图标；导航、文件树、工具状态及操作按钮使用统一的 45 种矢量图标。
- Windows Tk 无法稳定绘制彩色 emoji，因此消息中 1382 个受支持的单字符表情使用预生成的彩色 PNG；复制仍还原原始 Unicode 文本，代码和链接保持原文。
- 未收录的组合表情（例如部分肤色、旗帜和 ZWJ 序列）保留原始文本，不替换为不同的表情；这些序列的显示仍取决于系统字体。
- `make_ui_assets.py` 在构建时使用 Pillow 和系统 emoji 字体生成资源，运行时仅依赖 Tk。构建脚本自动执行该步骤，spec 同时打包图集和索引。
- 验证命令：`python -m unittest test_ui_icons test_chat_widgets -v`。

## GPU 监测闪窗修正

资源监测器会定期运行 `nvidia-smi`。Windows 下只设置 `capture_output=True`
仍会创建控制台，因此该调用显式使用 `CREATE_NO_WINDOW`，保留 GPU 监测和两秒超时。
`python -m unittest test_sysmon -v` 验证首次与重复探测、失败后停止重试，
并在 Windows 上启动真实控制台程序确认 `GetConsoleWindow()` 返回零。

## Work 侧栏浏览器

Windows x64 包内的 Sagix 在独立的 Revon 子进程中运行。界面复用 Qt WebEngine，普通网页默认使用安装目录下的 WebView2 固定版。首次打开先选择界面语言。浏览器数据按 Revon 主目录隔离在本机，升级不覆盖用户资料。

沙箱模式可手动浏览。要让 Work 操作页面，切到手动批准或完全访问，在 Sagix 核对六位配对码、选择标签，再授予只读或操作权限。收起侧栏会暂停操作。重新打开后点「交还 Agent」才能继续。停止共享、停止任务或当前回合结束会断开连接。浏览器启动失败时，侧栏会切回仅手动浏览的 Qt 页面。

构建时将 `REVON_SAGIX_SOURCE` 设为匹配 `installer/sagix.lock.json` 的 Sagix 源码目录，也可使用同版已安装的 `app\sagix`。构建脚本支持 `-SagixSource` 覆盖该路径，默认查找同级 Sulan 目录。构建机使用 Windows PowerShell 和 .NET Framework 4.8 编译桥接程序。离线构建时在 `-RuntimeCache` 中预置 `sagix-sdk.nupkg` 及锁定 URL 中的原名 CAB。只复制清单验证过的源码和界面资源，编译时将桥接程序定位到随包内核。

更新 WebView2 时同步更新清单里的固定版 URL 和 SHA-256。按[微软的固定版本分发说明](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)维护版本和 Windows 10 的读取执行权限。可先用 `-StageOnly` 验证冻结环境和内核，再启动 `dist\Revon\Revon.exe` 打开侧栏，确认网页进程的路径以 `app\sagix\webview2\msedgewebview2.exe` 结尾。

## Windows 基础安装包与能力包

Windows x64 安装包自带桌面 CPython 3.12.16、插件 CPython 3.14.10、Node.js 24.22.3 LTS 和 TypeScript 5.9.3。桌面使用与 Qt、OCR 兼容的解释器。安装目录下的 `runtimes\tsc.cmd` 使用同包的 Node.js，可以离线编译项目或用 `--noEmit` 检查类型。3D 预览使用预编译的 C++17 x64 DLL（ABI v2），保留 Python 回退。运行这些组件无需修改系统 PATH 或安装编译工具。

各组件的版本和校验值随包保存在 `runtimes\versions.json`。维护者在 `installer/runtimes.lock.json` 更新锁定值；运行 `installer/build-installer.ps1` 时会准备对应的桌面构建环境，发包前会实际编译并执行一个 TypeScript 程序、检查类型错误，并对比原生与 Python 渲染结果。

打开插件市场，对「AI 文本语种识别」或「Markdown 标题目录」点击「安装并授权本工作区」，就可以在当前工作区对话中调用。首次启用需下载该包锁定的依赖，之后可离线使用。撤销工作区授权会立即停止接受新调用。

能力包在独立子进程运行，依赖存于 revon 数据目录的 `pack-environments/<插件 ID>/<版本摘要>`。Python 包和 npm 包都要通过归档和解包内容校验。离线部署时可将同版本的 wheel 和 tgz 放进安装目录下的 `offline-packs`；文件名和 SHA-256 见 `revon-gui/pack_runtime.py`。本地第三方 Python 插件仍需单独确认信任。

## Windows 发布验收与内存采样

在登录的 Windows 桌面，从仓库根目录运行以下命令。使用 Python 3.12 及以上版本，验收主机需要 `psutil`、`pywin32`、`requests`，滑槽用例另需 `pywinauto`。指定已安装 Revon 的目录、干净的发布源码和本轮专用的新输出目录。使用滑槽用例时，当前模型应支持全部五档。

```powershell
python verify/windows_release.py --source D:/src/revon-release --install-dir D:/Revon/Desktop --output D:/QA/release-001 --receipt D:/QA/published.json --desktop-test verify/windows_effort_popup.py
```

流程依次打包并运行冻结版内核自检、覆盖安装并读回文件、从桌面快捷方式启动和测试、匿名回下载验。默认重建冻结运行时。若只改了应用源码，可用 `--frozen-runtime` 指向已核验的同版运行时目录。`--qt-python`、`--runtime-cache` 和 `--iscc` 可指定构建工具及缓存。

复测已有发布时，回执列出该版本的 `url`、`tag`、完整提交 `sha` 及 `assets`。每个附件映射到 `[字节数, "sha256:十六进制摘要"]`。重复打包会写入新的构建时间。覆盖安装校验对照本次构建，公开下载校验对照发布回执。首次发版时可指定尚不存在的回执路径。桌面通过后生成 `desktop-passed.json`，发布方上传其中的安装包并原子写入回执，验收器会额外核对公开安装包和本次安装包的摘要。

打包和可能加载模型的桌面验收使用同一把 Windows 互斥锁。其他验收脚本可用 `python verify/windows_release.py model-load -- 命令 参数` 包裹同步加载或首次推理，命令应在模型就绪后返回。已驻留且内存稳定的推理服务可以继续工作。对于独立启动的 llama.cpp 和 Ollama，验收器观察新进程及五秒内的私有内存增长，压缩期间遇到加载会结束自己的 Inno 子进程，等模型稳定后仅重试压缩。已完成的运行时检查和内核自检继续有效。`--min-commit-mib` 设置阶段开始所需的系统提交余量，`--wait-seconds` 设置就绪等待上限。

验收器记录系统提交余量和 Windows Job Object 的进程树私有提交峰值，后者包括已经退出的子进程。覆盖安装每约 40 毫秒采样，其他阶段每约 250 毫秒采样。每次尝试单独留档，`summary.json` 汇总四阶段结果。

安装记录的 `phases` 按 Inno 日志和文件读回的起止时间划分解压写盘、字体索引和读回校验。`sampled_tree_peak_bytes` 是该时段采到的进程树私有提交最大值，极短的尖峰可能落在采样间隔内。字体索引另记子进程自身的私有提交峰值，读回另记实际核对的文件数。

复测已有发布时，如果打包和安装均成功、桌面验收失败，可以用原命令和原输出目录追加 `--resume-desktop`。验收器先核对发布提交、重新计算安装包摘要、逐文件读回已安装内容，再启动桌面并生成新的尝试记录。

## 已知取舍

- **单文件模式**首次启动有约 1–3 秒解包时间（exe 内部的运行时解到临时目录）；
  想更快可改 spec 为 one-dir。
- Windows 安装器使用 Inno Setup。未签名安装包可能会触发 SmartScreen 提示。
- 3D 细节丰富的标志在 16px 下会糊成一团橙色——这是位图缩放的固有代价；
  若要求小尺寸清晰，需要另做一版简化图形。
