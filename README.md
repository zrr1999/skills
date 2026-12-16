# Zhan Rongrui 的个人代理技能

在 [skills](skills/) 里按名称浏览可安装的技能。只安装单项时，可将下面的 `pilot` 换成对应的目录名。

```sh
vpx skills add zrr1999/skills -g -y --agent cline --skill pilot
```

原先单独安装 `tech-preferences` 的用户请改装 [pilot](skills/pilot/SKILL.md)。技术选型和 Python 工具链配置会按需读取[个人技术偏好](skills/pilot/references/preferences.md)。

安装整套技能和外部工具前，先查看 [install.sh](install.sh) 和可选组。

```sh
bash install.sh --help
bash install.sh
```

`vpx skills update -g` 更新已登记来源。更新不会自动清除旧副本。移除同名技能前先核对来源，保留宿主自带的版本。

本地检查使用 Ruby、Python 3.11+ 和 prek，运行 `prek run --all-files`。
