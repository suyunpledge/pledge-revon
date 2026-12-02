# Revon 连续对话与长工程任务的缓存

Revon 通过 `EditorBridge → Agent.run → ModelRouter → HttpTransport` 复用原会话已经发出的请求历史。最初的连续对话实现参考了本机 DeepSeek Harness。

## 对照来源与取舍

早期审查读取了本机 `dsh-desktop/node_modules/@deepseek-ai/` 的 JavaScript 实现，包版本为 `0.1.5-rc.2`。

| 本地 DSH 文件 | 采用的设计 |
| --- | --- |
| `dsh-session/lib/index.js`，`Session.deriveMessages()` | 按真实消息表面派生历史；保留既有投影；表面被替换时重建。DSH 使用冻结对象，revon 用私有深拷贝隔离调用方修改 |
| `dsh-agent-loop/lib/index.js`，`step()` | 提示变化可追加到历史；工具变化或表面替换会开启新的请求序列 |
| 同文件中的请求上下文比较 | 缓存连续性应以实际请求上下文判断，不能仅比较用户可见聊天文本 |

revon 先前已拆分稳定系统头与易变运行信封，也有规则增量追加和缓存覆盖统计。本轮补齐跨 `run()` 的请求延续；没有引入 DSH 依赖，也没有复制其事件存储架构。

## 原问题与实现

旧流程把上一轮重建为普通 user/assistant 文本，丢掉任务契约投影、运行信封、原生工具调用及结果。即使系统头相同，下一轮也很快失配。

新增 `revon/conversation_prefix.py`，在成功结束且通过现有验收之后保存一份宿主请求快照。追问时，只有客户端普通聊天历史的摘要完全匹配，才恢复真实消息并追加本轮上下文与任务。客户端仍不能提交 system/tool 消息。

快照保存最终请求上下文及最终 assistant 回复，保留 OpenAI 推理字段和 Anthropic thinking/signature 块。`revon/toolwire.py` 同时修复无工具最终回复丢失 `reasoning_content` 的分支。工具历史只是上下文，恢复不会执行旧工具。

连续性保护覆盖系统头、冻结记忆、权限、上下文模式、路由模型/端点/账户/行为画像、工具声明和处理器身份。旧规则的来源与版本必须仍有效；新增规则走既有追加路径。历史被编辑、截断或切换分支，旧规则被改动/删除，失败或取消，均放弃复用并走正常组装。

宿主快照上限为 2 MiB。配置了快照路径的普通会话可在重建 Agent 后从磁盘恢复，恢复时仍校验会话历史、工具面和当前权限。桌面暂停任务的专用快照只存于当前实例。

## 长工程任务

压缩器在历史中原位替换要归档的中段，保持任务、计划与最新完整工具结果的顺序。若已经发送过的首组文件检索仍能放进预算，且替换后的上下文没有增大，就保留这组调用及其全部回执。验收失败、文件修改或回滚会使被取代的旧观察失效。宿主在提交压缩事务前再次检查工具配对和路由容量。可对照天枢开源提交 `2d0b22e` 中的 `src/compact/constants.ts` 和 `src/agent/compaction-split.ts`。

桌面 Work 每次生成都读取当前工作区与权限摘要，并把它放在固定的消息位置。同一工作区连续调用工具或重新打开会话时，环境描述可以与上次请求逐字匹配。权限或工作区改变时，新请求携带新值。Anthropic 适配层从最终请求计算可复用的历史，单独估算本轮输入和嵌套工具回执，已有系统头的命中回执只覆盖静态部分。

## 统计语义

`revon/protocol.py` 的轨迹跳过缺失、未知或不合法的缓存回执，记录原请求下标。未知间隔会切断断点比较，首请求未知时 `cold_start` 为 `null`。

`Agent._finish()` 的 `cache_hit_rate` 统一使用 `cache_coverage().all_observed`，按已观测输入 token 加权；完全没有回执时为 `null`。usage 事件附带已观测及未知请求数。原始 token 总量和计费账本不变。兼容字段 `avg_hit_rate` 仍是已观测请求比例的算术均值，分析总体命中率应使用 coverage。

`cache_prefix_reused` 是宿主恢复快照的诊断事件，不代表厂商已命中缓存。

对比两版时，应当分别记录整轮、压缩后的首请求和后续请求。`coverage` 的 `all_observed`、`rebuild` 和 `non_rebuild` 均报告 `uncached_tokens`，等于有效厂商回执中的输入 token 减去缓存读取 token。该组没有有效回执时为 `null`。本地逐字节相同的前缀只能说明请求可复用到哪个位置。

## 长任务的耗时核对

桌面 Code 直连 MiMo Token Plan 时，`model_request_timing` 记录建连（包括代理协商和 TLS）、发送、等待响应头和读取正文的耗时。复用已有连接时 `connect_ms` 为零。`headers_ms` 和 `first_body_ms` 都从请求开始累计，非流式响应只能量到响应头和第一个正文字节。模型内部排队、推理、生成第一个 token 的时间无法从这两个数拆出。

用同一任务对照两版时，分别统计每轮整轮耗时、压缩耗时、工具执行耗时和实际重试等待。并行工具组只计一次墙钟耗时。缓存回执不齐时，按双方均有回执的相同请求位置对比未命中 token，并标明覆盖范围。工具写入是否重复，以动作日志和实际结果文件核对。

## 早期连续对话专项验证

专项测试覆盖跨三轮追加、工具配对、两种协议的最终推理块、深拷贝、容量上限、失效条件和统计分母。编辑器集成测试使用实际 `HttpTransport.complete()` 生成最终 HTTP JSON，并在本地截获 I/O：同一追问中，相同消息前缀由旧流程的 **1 条增加至 5 条**，工具声明保持相同。此数字是该固定场景的消息前缀长度，不是 token 数或线上命中率。

本轮回归结果：核心 413 项（2 跳过）、客户端及运行链 206 项（1 跳过），共 **616 项通过、3 项跳过、0 失败**；专项包含在总数内。框架自检 **595/595**，代码预算 146 个文件通过，Git 空白检查通过。

复验核心与自检：`python -m unittest discover -s revon -t . -q`、`python -m revon.cli selftest`。单独复验最终请求体：`python -m unittest discover -s tests -p test_cache_continuation_entries.py -q`。

验证日志：`reports/dsh-cache-core.log`、`reports/dsh-cache-runtime.log`、`reports/dsh-cache-selftest.log`、`reports/dsh-cache-entries.log`。本轮未调用付费云模型，因此没有声称实测成本下降或厂商缓存命中率提升。

本轮独立补丁为 `reports/dsh-cache.patch`，文件清单为 `reports/dsh-cache-files.json`，修改前快照路径见 `reports/dsh-cache-backup.txt`。这些补丁以本轮开始时的工作区为基线，保留已有改动。
