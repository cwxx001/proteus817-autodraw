# proteus817-autodraw

用 Codex 在 Windows 上离线生成可编辑的 Proteus 8.17 SP2 单页原理图。你可以提供电路描述、参考图或接线表，让 Codex 将器件、引脚、网络和坐标整理成 JSON 蓝图，再写出 `.pdsprj`。绘图过程使用本机文件，可以同时在 Proteus 里做其他工作。

## 画一个真正的四路接点

[四电阻示例](examples/four-way.json)把四个 1 kΩ 电阻的内侧引脚接到原点，外侧接四个独立端口。四根线在中心电气相通。使用下列命令可以重画，并从保存的工程核对这个接点。

需要 Windows、Python 3.10 或更高版本，以及本机安装的 Proteus 8.17 SP2（已验证构建 37159）及配套器件库和 `Graph Based Simulation/Rescap.pdsprj` 范例模板。JSON 示例只用 Python 标准库。

在包含 `SKILL.md` 的目录打开 PowerShell，运行：

```powershell
py -3 scripts/autodraw.py probe
py -3 scripts/autodraw.py draw examples/four-way.json .\four-way.pdsprj
py -3 scripts/autodraw.py verify examples/four-way.json .\four-way.pdsprj
```

`probe` 返回 `ready` 后即可绘图。如果找不到软件，把 `$env:FISH_PROTEUS_EXE` 设为实际 `BIN\PDS.EXE` 的完整路径，然后重新运行。库或模板装在不同目录时，可以分别设置 `FISH_PROTEUS_LIBRARY` 和 `FISH_PROTEUS_TEMPLATE`。若报告 `Unsupported ... build`，说明本机文件与这个版本支持的构建不同。

本例的 `checks` 应显示 `off_grid: 0`、`grid_mm: 1.27`、`node_degrees: {"4": 1}`。它们分别表示所有受检电气点都落在 1.27 mm 网格上、中心有一个四路接点。可用 Proteus 打开 `four-way.pdsprj` 查看。再次绘图时选一个新文件名。`file_verified` 表示工程已写入并通过文件回读，仿真结果需另行测量。

## 在 Codex 中使用

从本仓库的 Releases 下载 `proteus817-autodraw-v0.1.0.zip`。解压，把整个 `proteus817-autodraw` 文件夹复制到 Windows 用户目录的 `.agents\skills\` 下。确认 `%USERPROFILE%\.agents\skills\proteus817-autodraw\SKILL.md` 存在。在本机 Codex 对话中输入：

> 用 $proteus817-autodraw 按 four-way 示例画四个 1 kΩ 电阻，在中心用一个真实的四路接点相连。把工程保存到当前工作区，并告诉我回读时查到了几个四路接点。

如果技能列表还没刷新，重启 Codex。[Codex 技能安装位置](https://developers.openai.com/codex/skills/)

还可以查询器件和引脚、画 T 形接点、共地线和带分支的总线，或用 [LED 示例](examples/led.json) 从两个元件开始。参考 [蓝图格式和命令](references/blueprint.md)。按图片复刻时，需要核对引脚、网名和原生渲染效果。图片中看不清的连接应由设计者确认。

## 许可证

本项目使用 [MIT License](LICENSE)。Fish for Proteus 和 proteus-automatic-api 的版权及修改说明见[第三方声明](THIRD_PARTY_NOTICES.md)。Proteus 软件、元件库、课程资料和许可证由使用者自行提供。
