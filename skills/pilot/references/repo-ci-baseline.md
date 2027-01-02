# 仓库基建与 CI 基线

新建项目初始化，或编写、统一仓库工具链、`.github/workflows` 流水线与分支保护门禁时的默认基线。按项目语言、运行平台、耗时和交付形态删减或扩充流水线，偏离时说明原因。

## `.github/workflows` 硬规范与按仓惯例

### 必须统一项

- **命名与分类**：工作流文件放 `.github/workflows/`，按四类前缀组织，且文件名（小写连字符）与顶层 `name:` 一致：
  - `policy-*.yml`（`Policy - ...`）：PR 标题正文校验与自动修复、Issue 标签、过期讨论清理；
  - `ci-*.yml`（`CI - ...`）：PR / 合并队列门禁检查与测试；
  - `ce-*.yml`（`CE - ...`）：定时或手动长周期质量审计、在线工作流审计、回归/模糊/变异/性能基准；
  - `cd-*.yml`（`CD - ...`）：发布流水线默认命名为 `cd-release.yml`（`CD - Release`，优先于 `cd-publish.yml`；专项部署按域命名如 `cd-docs.yml`）。每个 PR 都进入只读预检，构建范围按下文的文档变更规则确定。正式触发执行签名公证与公开 publish。
- **供应链与脚本安全**：
  - 全部第三方 Action 固定完整 40 位 commit SHA 与 `# vX.Y.Z` 版本注释，配套 `.github/renovate.json` 继承 `github>zrr1999/renovate-config`，不在未受 lockfile 或 Renovate 跟踪的脚本中硬编码工具版本；
  - 所有 `actions/checkout` 显式设 `persist-credentials: false`（只比较第一父提交时用 `fetch-depth: 2`，需要完整历史时用 `fetch-depth: 0`）；
  - 每个 job 显式设置 `timeout-minutes`；
  - 顶层声明最小 `permissions`（单一读权限工作流设 `contents: read`；多 job 权限不同时顶层设 `permissions: {}`，将 `contents: read`、`pull-requests: read`、`actions: write`、`security-events: write`、`contents: write` 收窄到具体 job）；
  - `run:` 脚本中禁止直接插值不可信 `${{ github.event.* }}` / `${{ inputs.* }}`，统一先绑定到 `env:` 再用引号包裹 `"$VAR"` 引用；
  - 写权限、发版或 `push: tags` 工作流显式禁用工具缓存（`cache: "false"`），满足 `zizmor` `cache-poisoning` 规则。
- **静态审计兜底**：仓库配置 `.github/arbitre.yaml`（`profile: default`），本地与 `ci-static-checks.yml` 运行 `mise run check`（含 `prek` 与 `zizmor`）及离线 `jdx/arbitre`（`online: "false"`）。
- **CD 标准命名、触发与 PR 基础构建硬要求**：通用发布工作流默认命名为 `cd-release.yml`（`CD - Release`，优先于 `cd-publish.yml`；存量已工作的 `cd-publish.yml` 不强制更名）。标准触发组合为 `pull_request` + `schedule`（按需开启 Nightly）+ `push: tags: ["v*"]` + `workflow_dispatch`（可按需加 `merge_group`；不依赖 `push: branches: ["main"]` 每次合入重复跑发布）。所有 `cd-*.yml` 都要监听 PR，默认执行与正式发布同源的构建和产物校验。仅当下文的文档判定能排除影响时，才可跳过对应的重型任务。PR 构建路径必须无发布凭据、无写权限、不绑定 `environment: release`，并发组设 `cancel-in-progress: ${{ github.event_name == 'pull_request' }}`（PR 推送新提交自动取消旧预检，绝不取消正式发版）。
- **必需门禁**：进入 Ruleset 的工作流禁止在顶层使用 `paths-ignore`，末尾提供 `required` 汇总 job 与固定展示名 `All Required Checks Passed (<Domain>)`（见下表）。

### 按仓惯例（存量已工作时不强行改写）

- `ci-*` 是否附加 `push: [main]`、多分支过滤写法，按仓库是否已接入 merge queue 或主干发布需求决定。
- `concurrency.group` 前缀命名风格（如 `${{ github.workflow }}-${{ github.event_name }}-${{ github.ref }}` 或 `ci-static-...`）保持同仓一致即可。
- 本地复合 Action 调用路径（`$/...` 与 `./.github/actions/...`）：默认优先 `$/...` 以满足严格 `zizmor`，存量已过检查的 `./.github/actions/...` 不必无故批量改写。
- 既有的工作流职责归属、命名与校验契约（如存量已正常工作的 `cd-publish.yml`、工作流文件与 `name:` 一致性测试、内部构件标识或安全审计 Ruleset 项）不无故搬迁或重构。

## 工具链锁定与任务入口

- 根目录放 `mise.toml` 与多平台 `mise.lock`（按需覆盖 `linux-x64`、`macos-arm64`），集中锁定本仓使用的 CLI（如 `prek`、`uv`、`node`、`gitleaks`、`lychee`、`osv-scanner`、`ast-grep`）供 Renovate `mise` manager 自动跟踪。锁定 `npm:` 工具时加 `[settings]` 下 `npm.package_manager = "npm"`，避免生成 `.mise/locks/`。
- `[hooks] postinstall` 在非 CI 自动运行 `prek install --prepare-hooks`；提供 `mise run check` 执行 `mise tasks validate`、`prek validate-config prek.toml` 与 `prek -c prek.toml run --all-files`；原任务脚本迁为 `mise` tasks，本地、hooks 与 CI 复用同一命令。
- 抽取共享本地 Action `.github/actions/setup-tools/action.yml` 封装固定 commit SHA 的 `jdx/mise-action`（暴露 `install`、`install_args`、`cache`）。仅当工作流配置了 `UV_CACHE_DIR` / `PREK_HOME` 且实际安装对应环境时，才在只读静态检查中额外缓存 `.artifacts/uv-cache` 与 `.artifacts/prek-cache`，避免缓存空目录。

## 必需门禁工作流与命名契约

进入分支保护 Ruleset 的工作流均在末尾提供固定 job ID `required`、展示名 `All Required Checks Passed (<Domain>)`，通过固定 SHA 的 `re-actors/alls-green` 校验 `needs`，默认拒绝 `failure`、`cancelled` 及未显式授权的 `skipped`。若仓库启用 `typos`，需在 `_typos.toml` 的 `[default]` 下添加 `extend-ignore-re = ["re-actors/alls-green"]` 以免误报。

| 工作流文件 | Workflow 名称 | Ruleset 检查名 | `allowed-skips` 规则 |
| --- | --- | --- | --- |
| `.github/workflows/policy-check.yml` | `Policy - Check` | `All Required Checks Passed (Policy)` | 仅在 `merge_group` 放行 `pr-message` |
| `.github/workflows/ci-static-checks.yml` | `CI - Static Checks` | `All Required Checks Passed (Static Checks)` | 仅放行明确条件跳过的子 job（如 `merge_group` 跳过 `codeql`） |
| `.github/workflows/ci-tests.yml` | `CI - Tests` | `All Required Checks Passed (Tests)` | 仅在 `scope` 明确判定无需运行时放行对应测试 job |

- **PR 策略（`zendev` v0.7.0+）**：`policy-check.yml` 监听 `pull_request`（`opened, edited, reopened, synchronize, ready_for_review`）与 `merge_group`，且因同时包含 `pr-message` 与 `required` 两个 job，必须在工作流顶层设 `permissions: {}`，将 `contents: read` 与 `pull-requests: read` 收窄到 `pr-message` job 内（`required` 继承 `{}`），同时满足 `zizmor` 与 SonarCloud `githubactions:S8264`。`pr-message` 从 `base.sha` sparse checkout `.github/pull_request_template.md` 与 `zendev.toml`，通过 `octokit/request-action` 拉取 PR 元数据，使用 `zendev-lab/zendev` 校验标题与非 Bot 正文。配套 `.github/workflows/policy-fix.yml`（`Policy - Fix`），通过 `workflow_run`（标 `# zizmor: ignore[dangerous-triggers] # arbitre ignore=dangerous-triggers`）监听 `["Policy - Check"]` 失败后自动规范化无歧义 PR 标题并重跑。`zendev.toml` 声明 `[message] profile = "zendev"`，`prek.toml` 配 `zendev-message-fix`（`commit-msg`）。
- **静态检查**：`ci-static-checks.yml` 接入 `setup-tools` 运行 `mise run check`（含 `prek` 与 `zizmor`）和官方 `jdx/arbitre`（`online: "false"`），按语言与风险面增补 CodeQL、依赖漏洞审计（如 OSV-Scanner 或 `cargo-deny`）与文档站严格构建等子 job。
- **契约边界**：统一检查名只修改 `required` job 展示名为 `All Required Checks Passed (*)`，须保留仓库既有工作流文件名/`name:` 一致性测试契约、内部构件标识（如 `Rill-preflight`）及可选的安全审计 Ruleset 项（如 CodeQL / Dependency Vulnerabilities）。

## 纯文档变更的检查范围

先查构建脚本、打包清单、测试和发布流程，按仓库列出不影响产物的说明文档。Markdown 可能是包描述、随包许可、生成器输入、发布说明或可执行示例。保留每个受影响的检查，例如 README 进入源码包时核对包内文件与元数据，站点内容变化时照常构建站点。轻量仓库直接全量检查即可。

- 多个工作流在检出后复用 `.github/actions/detect-changes/` 的组合 Action。工作流负责触发、权限、Runner 和依赖。优先复用已有轻量任务，或在 `scope` job 输出 `docs_only`，在分配 macOS、独占基准或大型矩阵之前决定是否运行。不要为几步检测另建可复用工作流。
- PR 和 `merge_group` 分别取 `pull_request.base.sha` 和 `merge_group.base_sha`，核对检出的 `HEAD` 与事件 SHA、第一父提交与基线，比较完整的合并结果。用 Git 的 NUL 分隔原始差异，关闭重命名检测，只有非空且全是允许范围内普通文件的新增或修改才可缩小范围。混合组、删除、改名、链接、模式变化、检测器自身变化或基线不明都保留完整检查。
- 保留策略、文档、安全检查和现有必需检查名。汇总任务无论上游结果如何都要运行，校验检测成功、输出与实际结果一致，仅在明确命中时动态允许相应的 `skipped`。拒绝失败、取消和意外跳过。不要在工作流顶层按路径过滤必需检查。
- 需要优化主线 push 时，核对 `before` 是检出提交的祖先并比较整个范围，零值、缺失或不可验证时全跑。标签、Nightly、手动发布和演练沿用原来的验证与权限。
- 用真实 Git 树覆盖纯文档、文档混代码、产物输入和异常基线。分别验证 PR 与合并队列的作业选择、汇总失败路径和 Runner 分配，区分隔离回放与线上运行。跨仓推广优先近期有实质更新且耗时明显的主力仓库，低活跃项目积累多项改进后再一起处理。

## 流水线职责边界与标准 CD 模板

### PR 基础构建与 Nightly 边界

- **测试与构建分工**：`ci-tests.yml` 负责单元、集成测试与覆盖率。`cd-*.yml` 在每个 PR 上做只读预检，按上述范围运行发布模式编译、wheel/sdist/tarball/应用包/installer 打包、`--dry-run` 部署、静态链接、版本与 smoke 验证。公开发布、更新源写入和需要正式私钥或公证凭据的步骤只在授权的发布路径执行。
- **Nightly 与质量基线**：开启每日定时 Nightly（`schedule`）的发布仓，Nightly 与 Stable 保持一致的签名、公证、核心交付校验与发布前验证链；不靠删减正式验证门禁换取快速发布。耗时极长的全量回归、模糊测试、变异测试、性能基准与严格在线工作流审计（`jdx/arbitre` `online: "strict"`，限 `refs/heads/main`）放到 `ce-*.yml`（`CE - ...`）。

### 受保护分支 CD 发布模板（带签名 / `release` 环境凭据）

1. **标准触发与并发**：默认命名为 `cd-release.yml`（`CD - Release`），标准触发组合为 `pull_request`（每个 PR 跑只读预检）+ `schedule`（定时 Nightly，按需）+ `push: tags: ["v*"]`（正式标签发布）+ `workflow_dispatch`（手动发版或演练，含 `version`/`tag` 与可选 `tag_sha` 输入），不在 `push: branches: ["main"]` 上每次合入重复跑发布；并发组按事件与 PR/标签/引用隔离，并设 `cancel-in-progress: ${{ github.event_name == 'pull_request' }}`，PR 新提交取消旧预检，绝不取消正在进行的正式发布或公证等待。
2. **Tag 转发锁主干**：`push: tags` 触发轻量 `dispatch` job（`if: github.event_name == 'push' && github.event.created && !github.event.deleted`，权限仅 `actions: write`），通过 `gh workflow run <workflow>.yml --ref main` 转发标签名与 `tag_sha`（`github.event.after`），确保只有受保护 `main` 分支能访问 `release` environment 凭据。
3. **来源校验与演练模式**：`main` 侧的 `source` / `plan` job 核对目标提交在 `main` 祖先链上，并确认 `tag_sha` 指向不可变标签对象；`workflow_dispatch` 留空 `tag_sha` 时进入“只构建、不发布、不改更新源”的演练模式（rehearsal）。
4. **PR 基础构建与正式发布隔离**：优先将无需私钥的编译、打包与产物校验独立于 `environment: release`，使 `pull_request` 与正式发布共用同一构建路径，PR 跑完到最终产物自检即止，**仅**将需要 `release` 环境凭据的签名/公证与 `publish`（`permissions: contents: write`）限制在 `main` 正式发布或演练事件中。若目标平台必须在正式 `build` job 绑定 `environment: release`（如 macOS 证书签名与公证）或仅限 `main` 的独占发版 Runner，则同文件必须提供只读无凭据的 PR 基础构建路径（复用同一编译打包命令，跳过签名/公证、独占发版池与 `publish`），保留所有可能影响产物的 PR 基础构建。正式 `publish` job 须显式关闭缓存、再次校验摘要、`ls-remote` 标签未漂移与测试报告完整，先建 Draft Release 并逐项核对远端 SHA-256 摘要，确认无误后再 `--draft=false --verify-tag` 公开（支持重试幂等，拒绝覆盖已公开资产）并快进更新 feed 分支。

## 自托管 Runner（Manifold JIT）规范

- **默认首选托管环境**：普通静态检查、轻量单测、包校验默认使用 GitHub-hosted runner（`ubuntu-latest`、`xcode-27`）。
- **重算力 / 独占真机场景**：Chromium 引擎编译、原生客户端发布构建与真机性能基准等重任务使用 Manifold JIT runner：
  - **固定双标签写法**：直接在 `runs-on` 写 `[<pool-label>, "manifold-run-${{ github.run_id }}-${{ github.run_attempt }}"]`，不通过 GitHub 仓库变量传递 runner 标签；
  - **PR 与主干信任隔离**：PR 只读基础构建（含 `cd-*.yml` 的 PR 基础 build）仅调度一次性隔离池（如 `*-pr` / `*-ci` 标签）或 GitHub-hosted runner，可信主干构建与发版池（如 `manifold-macos-arm64-engine`、`manifold-macos-arm64-node-release`）只允许 `main` 触发；**不能因正式发版绑定了 `main` 专属池，就省略 `cd-*.yml` 的 PR 基础构建**；
  - **整机独占基准排队**：使用 `*-full` 整机池的 `ce-*.yml`（如原生性能基准）在并发组设置 `concurrency: { group: <full-label>, queue: max }`，保证在调度前串行排队；
  - **离线审计登记**：将工作流用到的所有自托管标签登记到 `.github/arbitre.yaml` 的 `self-hosted-runner.labels`，确保离线 `jdx/arbitre` 通过。

## 按项目形态删减与扩充流水线

- **按需删减**：纯文档、配置或规则集仓库省略 `ci-tests.yml`（Ruleset 仅要求 `Policy` 与 `Static Checks` 两项）；轻量快速测试仓省略 `scope` job 直接全量执行；普通开源包（PyPI/crates/npm 等无受保护桌面签名环境）可省略 `dispatch --ref main` 直接由 tag 触发发布，但新建发布工作流仍默认命名为 `cd-release.yml`（`CD - Release`）并保持标准触发组合（`pull_request` + `push: tags: ["v*"]` + `workflow_dispatch`，按需 `schedule`），在每个 PR 上按上述范围验证构建打包并跳过 `publish` / `github-release`；不支持 Ruleset 的私有 Free 仓保持相同工作流与 `required` 门禁，方便后续公开接入。
- **按需扩充（不挂 `All Required Checks Passed (*)`，由工作流原生状态或 `needs` 依赖链表达结果）**：
  - `ce-*.yml`（`CE - ...`，定时或手动）：严格在线工作流审计（`jdx/arbitre` `online: "strict"`，限 `refs/heads/main`）、全量 Git 历史密钥扫描、外部链接检查，以及高耗时模糊、变异、回归或性能基准评测；
  - `cd-*.yml`（`CD - ...`，发布流默认 `cd-release.yml` / `CD - Release`）：标准触发为 `pull_request` + `schedule`（按需）+ `push: tags: ["v*"]` + `workflow_dispatch`，每个 PR 按上述范围验证只读构建与打包，正式触发执行多平台构建打包、签名与公证、OIDC 来源证明（如 `packslip`）、安装验收与 Release 发布；
  - 其他 `policy-*.yml`：如 issue 标签同步、讨论区定期清理，坚持最小权限。

## Ruleset 与存量迁移顺序

- 公开仓 Ruleset 固定要求上述 2–3 项 `All Required Checks Passed (*)`（GitHub Actions 集成 ID 为 `15368`），后续增删测试矩阵、CodeQL 语言或 `scope` 不再破坏分支规则。
- 存量仓切换必须先在 PR 跑通新名称的全部必需检查，再切换 Ruleset 并于状态转为可合并后合入，不绕过分支保护。修改 Ruleset、合入与远端操作各自需要明确授权。
