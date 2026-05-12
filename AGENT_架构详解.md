# nanobot Agent 详细架构（含子智能体 asyncio 与 ReAct 循环）

> 适用代码版本：当前仓库 `nanobot-main`  
> 聚焦范围：仅 Agent 实现相关（不展开网关/渠道接入细节）

---

## 1. 总览：Agent 是分层架构，不是单一循环

核心由 6 层组成：

1. `AgentLoop`：消息编排与会话级调度（主入口）
2. `AgentRunner`：通用“LLM + 工具调用”执行内核
3. `ContextBuilder + SessionManager + MemoryConsolidator`：上下文/会话/记忆压缩
4. `ToolRegistry + Tool`：工具注册、校验、执行
5. `LLMProvider` 抽象及实现：模型调用与重试/流式兼容
6. `SpawnTool + SubagentManager`：子智能体异步委托执行

关键文件：

- `nanobot/agent/loop.py`
- `nanobot/agent/runner.py`
- `nanobot/agent/subagent.py`
- `nanobot/agent/tools/spawn.py`
- `nanobot/agent/context.py`
- `nanobot/agent/memory.py`
- `nanobot/session/manager.py`
- `nanobot/agent/tools/registry.py`
- `nanobot/providers/base.py`

---

## 2. 主智能体主流程（AgentLoop）

`AgentLoop` 负责把“消息、会话、工具、模型、输出”串起来。

### 2.1 生命周期主路径

1. 从 `MessageBus.inbound` 取消息
2. 同会话串行锁（`_session_locks`），跨会话并发（`Semaphore`）
3. 处理命令（如 `/stop`、`/new`、`/status`）
4. 预压缩记忆（`maybe_consolidate_by_tokens`）
5. 构建上下文消息（system + history + runtime + current message）
6. 进入 `AgentRunner.run(...)`
7. 保存新轮次会话（含工具调用消息）
8. 后台触发记忆压缩
9. 将最终回复推入 `MessageBus.outbound`

### 2.2 默认工具注册

在 `_register_default_tools()` 中注册：

- `read_file` / `write_file` / `edit_file` / `list_dir`
- `exec`（受配置控制）
- `web_search` / `web_fetch`
- `message`
- `spawn`
- `cron`（有 cron_service 时）
- MCP 工具（运行时连接成功后动态挂载）

---

## 3. 子智能体如何用 asyncio 实现（重点）

## 3.1 触发入口：主智能体的 `spawn` 工具

主模型在工具调用阶段发起 `spawn(task, label?)`：

- `SpawnTool.execute()` 只做转发，调用 `SubagentManager.spawn(...)`
- 主循环在每轮会先 `set_context(channel, chat_id)` 给 `spawn`，用于回传路由

对应文件：

- `nanobot/agent/tools/spawn.py`
- `nanobot/agent/loop.py`

## 3.2 真正创建子智能体：`asyncio.create_task`

`SubagentManager.spawn()` 的核心是：

```python
bg_task = asyncio.create_task(
    self._run_subagent(task_id, task, display_label, origin)
)
```

并维护两张索引表：

- `_running_tasks: dict[task_id, asyncio.Task]`
- `_session_tasks: dict[session_key, set[task_id]]`

这意味着：

- 子智能体是**同进程、同事件循环中的后台协程任务**
- 不是新进程，不是新服务实例

## 3.3 子智能体执行体 `_run_subagent()`

子智能体执行时：

1. 临时新建独立 `ToolRegistry`
2. 注册子智能体可用工具（文件/exec/web）
3. 组装子智能体 system prompt + task
4. 调用同一个 `AgentRunner.run(...)`
5. 成功或失败后统一 `_announce_result(...)`

### 子智能体工具集特点

- 有：`read_file/write_file/edit_file/list_dir/exec/web_search/web_fetch`
- 无：`message`、`spawn`、`cron`、`mcp_*`

因此子智能体不能直接回用户，也不能递归再 spawn。

## 3.4 结果回传：不是直接出站，而是 system 回注

`_announce_result()` 会构造：

- `InboundMessage(channel="system", sender_id="subagent", chat_id="origin_channel:origin_chat_id", content=...)`

再 `publish_inbound` 回主循环。  
主循环收到 `system` 消息后，会恢复原会话并再跑一次主 Agent，输出面向用户的自然语言总结。

这就是典型的“异步 worker + 主控汇总”的架构。

## 3.5 取消机制（asyncio 协作取消）

- `/stop` 会调用 `loop.subagents.cancel_by_session(session_key)`
- `cancel_by_session()` 对相关 `asyncio.Task` 执行 `task.cancel()`
- `await gather(..., return_exceptions=True)` 收敛取消

---

## 4. 内部 ReAct 循环是什么样的（重点）

这个项目采用的是 **Function-Calling 形态的 ReAct**（不是文本解析版 Thought/Action/Observation）。

## 4.1 AgentRunner 的循环骨架

`AgentRunner.run(spec)` 的每一轮：

1. 调 `provider.chat_with_retry(...)` 或流式版本
2. 若模型返回 `tool_calls`：
   - 追加 assistant 工具调用消息（含 tool_calls、reasoning 字段）
   - 执行工具（并发或串行）
   - 把每个工具结果以 `role=tool` 追加消息链
   - 进入下一轮
3. 若无 `tool_calls`：
   - 视为最终回答，结束循环

停止条件：

- `completed`：拿到最终文本
- `error`：模型错误
- `tool_error`：工具错误（`fail_on_tool_error=True` 时）
- `max_iterations`：超过最大工具轮次

## 4.2 与经典 ReAct 的映射

- Thought：模型内部推理 + `reasoning_content/thinking_blocks`
- Action：`tool_calls`
- Observation：`role=tool` 的工具结果消息
- Repeat：继续下一轮模型调用直到 final answer

## 4.3 主智能体与子智能体在 ReAct 参数上的差异

- 主智能体：
  - `concurrent_tools=True`
  - 轮次上限由配置 `max_tool_iterations`（默认 40）
- 子智能体：
  - 默认串行工具执行（未开 `concurrent_tools`）
  - `max_iterations=15`
  - `fail_on_tool_error=True`（工具错误即停止并上报）

---

## 5. 上下文、会话、记忆如何支撑 ReAct 长程运行

## 5.1 ContextBuilder

system prompt 由以下拼接：

- 身份与运行时策略
- 工作区 bootstrap 文件（`AGENTS.md/SOUL.md/USER.md/TOOLS.md`）
- 长期记忆 `MEMORY.md`
- skills 摘要（可按需读 `SKILL.md`）

current user message 前会注入 runtime context（当前时间、channel、chat_id）。

## 5.2 SessionManager

会话持久化为 jsonl，`get_history()` 会修剪非法起点，避免 orphan tool result 破坏下一轮 tool calling。

## 5.3 MemoryConsolidator

按 token 预算归档旧消息到：

- `memory/MEMORY.md`
- `memory/HISTORY.md`

通过 `last_consolidated` 只归档未归档区间，降低上下文膨胀风险。

---

## 6. 子智能体 + ReAct 的完整时序（简化）

```text
User -> AgentLoop
AgentLoop -> AgentRunner (主 ReAct 循环)
AgentRunner -> LLM: tools schema + messages
LLM -> AgentRunner: tool_call(spawn)
AgentRunner -> SpawnTool -> SubagentManager.spawn
SubagentManager -> asyncio.create_task(_run_subagent)

...子智能体后台执行自己的 ReAct 循环...

SubagentManager._announce_result -> MessageBus.inbound(system/subagent)
AgentLoop 处理 system 消息 -> 再次进入主 ReAct 循环
主智能体汇总后 -> MessageBus.outbound -> User
```

---

## 7. 复刻同款架构的最小清单

如果你要自己实现同类架构，至少保留这些设计点：

1. 一个独立 `AgentRunner`（与主/子智能体复用）
2. `ToolRegistry` 与 schema 校验机制
3. 会话级串行锁 + 跨会话并发门控
4. 子智能体采用 `asyncio.create_task` 后台执行
5. 子智能体结果通过“回注主循环”统一汇总，不直接对用户输出
6. token 驱动的历史归档机制（避免上下文爆炸）
7. 统一的停止/取消语义（主任务与子任务联动）

---

## 8. 当前实现的几个工程注意点

1. 子智能体当前没有独立并发上限，可能积压后台任务。
2. 主智能体可按配置禁用 `exec`，但子智能体代码当前默认仍注册 `exec`（能力边界不一致）。
3. 子智能体默认不继承主会话完整历史，更偏“任务 worker”，不是主智能体完整镜像。

---

## 9. 一句话总结

`nanobot` 的 Agent 实现本质是：**主循环编排 + 共享 ReAct 内核 + asyncio 子任务委托 + system 回注汇总**。  
其中子智能体不是独立服务，而是事件循环内受控后台协程，这是这套架构最关键的实现特征。

