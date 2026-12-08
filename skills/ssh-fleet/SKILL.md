---
name: ssh-fleet
description: 维护私有 SSH 设备清单、host key 和 auto-config 生成配置。可离线审计，清单编辑、信任变更、连接和应用各自授权。
---

按用户路径、SSH_FLEET_ROOT、~/workspace/zrr1999/fleet-config 的顺序定位私有仓库，核对分支和已有改动。只认 devices.toml 和 trust/known_hosts。审计只读。Git 交付交 git-workstreams，不能推导领域权限，反之亦然。

- 先读全量清单和目标信任项。版本 1 含 domain 和 devices。稳定的 name 是唯一 SSH 别名，限小写字母、数字和连字符。每台一个 group 和 hostname。按需加 description 和不重复的 tags，server 供 Ansible 分组。无能力就省略对应表。
- ssh 需要 user，默认端口 22 和关闭转发时省略默认项。受管主机在 domain 下，addresses 的 public 或 private 各用 value 或 source 与 key 的组合。不得保存或输出私钥、密码、令牌、套接字或环境文件。
- 退役删除整条记录，不加生命周期字段，不顺带清理 DNS、账号、信任或在线配置。按本机 auto-config 帮助严格校验整份清单，重复、未知字段、坏地址或引用均阻断。渲染到临时目录审阅全部差异，用 `ssh -G -F <配置> <别名>` 检查展开，不能据此宣称连通。
- 换钥须明确授权。确认主机、端口、算法和散列项，经独立可信渠道比对指纹。ssh-keyscan 仅采集候选。连接另需授权并先核实目标和信任，不关闭校验。
- 只有明确要求应用时才写入已审阅的结果。核对路径、回滚、手写区段和权限，原子替换后复查。报告事实源、目标、校验及未执行操作。
