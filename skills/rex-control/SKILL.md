---
name: rex-control
description: 从当前单个本机 Rex 会话中统筹监控、事件盯盘、安全派发与人工交接其他所有本地 Rex 会话（如并行的 agy、codex、pi、gemini 与后台验证窗格）。仅覆盖本机单台 Rex Server 内的多会话调度；不用于基础单窗格排版（交给 rex），也不处理跨机器（-S）编排。
---

## 核心原则

- **唯一状态源**：全部会话、窗格和运行态以当前本机 **Rex Server** 为准，不维护外部数据库或自建锁表。
- **范围边界**：默认仅作用于本机单个 Rex Server，不做跨主机 `-S` 编排；基础开窗、分屏等常规操作直接遵循 Rex 内置技能。
- **统一入口**：优先通过 [`rex_ctl.py`](scripts/rex_ctl.py)（运行 `python3 <技能目录>/scripts/rex_ctl.py ...`）完成巡检与门禁校验；缺少对应子命令或需底层操作时退回原生 `rex` CLI 并说明限制。

## 日常调度流程

1. **先 `overview`，再按需 `peek`（控制上下文膨胀）**
   - 巡检全局优先运行 `overview`（可选 `--git` 标注分支与脏状态、`--json` 输出结构化数据）。结果会自动排除自身 `$REX_BLOCK` 窗格，并按 `blocked → error → done → working → running → idle` 排序。
   - **禁止**把所有窗格全量 `capture` 一遍。仅当窗格没有 `OSC 7501` 摘要（如 `running` 或无 `msg` 的 `done`）、出现 `error`、或需核对终态输出时，再对该目标执行 `peek <target> --lines 60`。
2. **后台 `watch` 盯盘（替代轮询）**
   - 当用户要求盯着多个子会话或等待完成/阻塞时，在后台运行 `watch --targets <...>`（默认监听 `blocked,error,done`、终端 `child_exited` 与 `session_destroyed`，自动过滤当前窗格）。
   - 等待后台事件退出后即时唤醒汇报，**禁止**写 `sleep` 循环反复抓屏。
3. **安全派发与隔离创建（`send` / `spawn`）**
   - **派发后续指令**：`send <target> --text ...` 默认强制拦截三类风险：① 自身 `$REX_BLOCK`；② `working` 中的 Agent（需显式 `--force`）；③ `blocked` 等待人工审批的窗格（需显式 `--allow-blocked`）。发长文本时用 `--text -` 经 stdin 传入，可用 `--rename-window` 顺手给匿名 `Window ...` 补语义名称。
   - **新开子会话**：先看 `overview`。若目标真实路径上已有非 `idle` 窗格，`spawn` 默认报错阻止。需要并发写入同一仓库时，按 `git-workstreams` 先借用或新建隔离工作树，再用 `<repo>-<task>` 命名拉起独立会话。
4. **人工接管与安全清理（`handoff` / `reap`）**
   - 需要用户亲自批准权限、回答提问或接管交互时，执行 `handoff <target>`（将焦点切到目标窗格并通过连接的 Rex App 执行 `session.select`）。若客户端未开启 Remote Control 或存在多个客户端未指定 `--client`，直接向用户转述原因与 `session/window` 标识，**不擅自**修改客户端设置。
   - 收尾清理前先跑只读 `reap` 检查 `done`/`idle`/`error` 窗格对应工作区的 Git `dirty` 与 `ahead` 计数，核对后再交由用户确认关闭。

## 三档授权边界

- **可直接执行**：`overview`、`peek`、`reap`、后台 `watch`、为匿名窗口/会话补语义命名。
- **按用户明确指令执行**：向 `idle` 或 `done` 的目标窗格 `send` 下一步任务、在无写冲突目录或隔离工作树 `spawn` 新会话、`handoff` 切换桌面端焦点。
- **必须先报请用户拍板**：处理 `blocked`（`permission` / `question` / `auth`）并决定是否 `--allow-blocked` 写入、向 `working` 会话发 `--force` 或 `ctrl+c` 中断、`rex block close` / `rex kill` 销毁会话或强制共用同一可写目录并发。

## 能力退化处理

- 若目标程序未发送 `OSC 7501`（如普通脚本或特定 CLI 只显示 `running` 而无结构化状态），以 `foreground` 进程名、`child_exited` 和按需 `peek` 兜底，不靠猜测伪造进度。
- 若本机启动于 Rex 外（`REX_BLOCK` 与 `rex whoami` 均无自身 `block_id`），先如实说明当前会话未绑定自身窗格，再显式指定目标操作。
