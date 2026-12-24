# 仓库基建与 CI 基线

新建项目初始化或统一存量仓库工具链、GitHub Actions 流水线与分支保护门禁的默认基线。按项目语言、运行平台、耗时和交付形态删减或扩充流水线，偏离时说明原因。

## 工具链锁定与任务入口

- 根目录放 `mise.toml` 与多平台 `mise.lock`（按需覆盖 `linux-x64`、`macos-arm64`），集中锁定本仓使用的 CLI（如 `prek`、`uv`、`node`、`gitleaks`、`lychee`、`osv-scanner`、`ast-grep`）供 Renovate `mise` manager 自动跟踪。锁定 `npm:` 工具时加 `[settings]` 下 `npm.package_manager = "npm"`，避免生成 `.mise/locks/`。
- `[hooks] postinstall` 在非 CI 自动运行 `prek install --prepare-hooks`；提供 `mise run check` 执行 `mise tasks validate`、`prek validate-config prek.toml` 与 `prek -c prek.toml run --all-files`；原任务脚本迁为 `mise` tasks，本地、hooks 与 CI 复用同一命令。
- 抽取共享本地 Action `.github/actions/setup-tools/action.yml` 封装固定 commit SHA 的 `jdx/mise-action`（暴露 `install`、`install_args`、`cache`）。仅当工作流配置了 `UV_CACHE_DIR` / `PREK_HOME` 且实际安装对应环境时，才在只读静态检查中额外缓存 `.artifacts/uv-cache` 与 `.artifacts/prek-cache`，避免缓存空目录；涉及写权限、发版或 `push: tags` 的工作流显式设 `cache: "false"`，满足 `zizmor` `cache-poisoning` 规则。本地 Action 调用优先使用 `$/...` 自仓库语法以通过严格 `zizmor`。

## 必需门禁工作流与命名契约

进入分支保护 Ruleset 的工作流均在末尾提供固定 job ID `required`、展示名 `All Required Checks Passed (<Domain>)`，通过固定 SHA 的 `re-actors/alls-green` 校验 `needs`，默认拒绝 `failure`、`cancelled` 及未显式授权的 `skipped`。若仓库启用 `typos`，需在 `_typos.toml` 的 `[default]` 下添加 `extend-ignore-re = ["re-actors/alls-green"]` 以免误报。

| 工作流文件 | Workflow 名称 | Ruleset 检查名 | `allowed-skips` 规则 |
| --- | --- | --- | --- |
| `.github/workflows/policy-check.yml` | `Policy - Check` | `All Required Checks Passed (Policy)` | 仅在 `merge_group` 放行 `pr-message` |
| `.github/workflows/ci-static-checks.yml` | `CI - Static Checks` | `All Required Checks Passed (Static Checks)` | 仅放行明确条件跳过的子 job（如 `merge_group` 跳过 `codeql`） |
| `.github/workflows/ci-tests.yml` | `CI - Tests` | `All Required Checks Passed (Tests)` | 仅在 `scope` 明确判定无需运行时放行对应测试 job |

- **PR 策略（`zendev` v0.7.0+）**：`policy-check.yml` 监听 `pull_request`（`opened, edited, reopened, synchronize, ready_for_review`）与 `merge_group`，且因同时包含 `pr-message` 与 `required` 两个 job，必须在工作流顶层设 `permissions: {}`，将 `contents: read` 与 `pull-requests: read` 收窄到 `pr-message` job 内（`required` 继承 `{}`），同时满足 `zizmor` 与 SonarCloud `githubactions:S8264`。`pr-message` 从 `base.sha` sparse checkout `.github/pull_request_template.md` 与 `zendev.toml`，通过 `octokit/request-action` 拉取 PR 元数据，使用 `zendev-lab/zendev` 校验标题与非 Bot 正文。配套 `.github/workflows/policy-fix.yml`（`Policy - Fix`），通过 `workflow_run`（标 `# zizmor: ignore[dangerous-triggers] # arbitre ignore=dangerous-triggers`）监听 `["Policy - Check"]` 失败后自动规范化无歧义 PR 标题并重跑。`zendev.toml` 声明 `[message] profile = "zendev"`，`prek.toml` 配 `zendev-message-fix`（`commit-msg`）。
- **静态检查**：`ci-static-checks.yml` 接入 `setup-tools` 运行 `mise run check`（含 `prek` 与 `zizmor`）和官方 `jdx/arbitre`（`online: "false"`），按语言与风险面增补 CodeQL、依赖漏洞审计（如 OSV-Scanner 或 `cargo-deny`）与文档站严格构建等子 job。
- **测试作用域与契约边界**：禁止在 `ci-tests.yml` 顶层用 `paths-ignore` 跳过纯文档 PR，否则会卡死 Ruleset。需要跳过耗时测试时增加轻量 `scope` job 计算变更范围（`merge_group` 强制全量；若工作流还监听 `push` 主分支，则计算 `before...after` 提交区间并在零哈希或非祖先提交时回退全量），在 `required` job 调用 `re-actors/alls-green` 前先断言 `scope` 输出与跳过状态一致，避免测试被静默跳过。统一检查名只修改 `required` job 展示名为 `All Required Checks Passed (*)`，须保留仓库既有工作流文件名/`name:` 一致性测试契约、内部构件标识（如 `Rill-preflight`）及可选的安全审计 Ruleset 项（如 CodeQL / Dependency Vulnerabilities）。

## 按项目形态删减与扩充流水线

- **按需删减**：纯文档、配置或规则集仓库省略 `ci-tests.yml`（Ruleset 仅要求 `Policy` 与 `Static Checks` 两项）；轻量快速测试仓省略 `scope` job 直接全量执行；不支持 Ruleset 的私有 Free 仓保持相同工作流与 `required` 门禁，方便后续公开接入。
- **按需扩充（不挂 `All Required Checks Passed (*)`，由工作流原生状态或 `needs` 依赖链表达结果）**：
  - `ce-*.yml`（`CE - ...`，定时或手动）：严格在线工作流审计（`jdx/arbitre` `online: "strict"`，限 `refs/heads/main`）、全量 Git 历史密钥扫描、外部链接检查，以及高耗时模糊、变异、回归或性能基准评测；
  - `cd-*.yml`（`CD - ...`，PR 只读预检 + tag 或定时发布）：多平台构建打包、签名与公证、OIDC 来源证明（如 `packslip`）、安装验收与 Release 发布；凭据与写权限隔离在发布 job，并发组设 `cancel-in-progress: ${{ github.event_name == 'pull_request' }}`，不取消正式发版；
  - 其他 `policy-*.yml`：如 issue 标签同步、讨论区定期清理，坚持最小权限。
- **依赖治理**：`.github/renovate.json` 继承 `github>zrr1999/renovate-config`，全部第三方 Action 固定完整 40 位 commit SHA 与版本注释，避免在不受 lockfile 或 Renovate 跟踪的脚本中硬编码工具版本。

## Ruleset 与存量迁移顺序

- 公开仓 Ruleset 固定要求上述 2–3 项 `All Required Checks Passed (*)`（GitHub Actions 集成 ID 为 `15368`），后续增删测试矩阵、CodeQL 语言或 `scope` 不再破坏分支规则。
- 存量仓切换必须先在 PR 跑通新名称的全部必需检查，再切换 Ruleset 并于状态转为可合并后合入，不绕过分支保护。修改 Ruleset、合入与远端操作各自需要明确授权。
