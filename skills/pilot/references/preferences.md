# 个人技术偏好

先看现有栈、兼容性、工期和 ~/workspace 的自研项目。偏离基线时说明原因。单次建议不自动写入长期偏好或发布 Issue。

- Python 默认从 3.12 起，项目约束优先。pyproject.toml 统一解释器、ruff 和 ty 目标，uv 管环境和锁。ruff 检查与格式、ty 检查走隔离的 uvx。pytest 与插件放开发依赖，在项目中用 uv run pytest。prek 和 CI 复用本地检查，依赖更新用 Renovate。迁移前后对比测试，不静默丢规则。
- 内部数据优先 dataclasses，运行时校验或序列化用 Pydantic v2。后端 FastAPI，前端 Svelte，先评估 Vite+ 再按兼容性选 Vite。配置 TOML，CI 用 YAML，交换与结构化日志用 JSON。工具版本与任务入口默认用 mise（mise.toml + mise.lock），存量无工具锁定需求时可保留 just。容器用 OCI，macOS 常驻任务用 launchd。
- DSL 和面向代理的 CLI 先看 Spore、basic-cli，张量和表达式看 Volvox、gonidium。skills 放可复用行为，loom 放协作状态。工程规范看 zendev，内循环执行看 warp。CLI 的薄 Action 默认同仓，发布节奏或受众独立时再拆。新建项目或统一仓库工具链、GitHub Actions 流水线与分支保护时，见[仓库基建与 CI 基线](repo-ci-baseline.md)。
