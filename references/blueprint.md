# 脚本和蓝图

从技能目录运行。可用绝对路径调用脚本，例如工作区里的 `.venv-proteus\Scripts\python.exe`。JSON 和 `.pdsprj` 输出到用户指定工作区。可选的 `--exe` 放在子命令前面，用于选择本机的 8.17 SP2 `BIN\PDS.EXE`，只从文件读取版本等信息。

```powershell
python scripts/autodraw.py probe
python scripts/autodraw.py search 74HC245
python scripts/autodraw.py device RES --library DEVICE
python scripts/autodraw.py draw examples/led.json .\led.pdsprj
python scripts/autodraw.py verify examples/led.json .\led.pdsprj
python scripts/autodraw.py inspect .\led.pdsprj
```

下面是一个独立的两元件测试，器件未指定坐标时自动排布。库体导入与物理封装/仿真模型支持程度随库而变。

```json
{
  "title":"LED output",
  "devices":[{"ref":"R1","device":"RES","library":"DEVICE","value":"1k"},{"ref":"D1","device":"LED-RED","library":"ACTIVE"}],
  "nets":[
    {"name":"DRIVE","pins":["R1.1"],"terminal":{"kind":"input","name":"DRIVE"}},
    {"name":"LED_A","pins":["R1.2","D1.A"],"style":"wires"},
    {"name":"GND","pins":["D1.K"],"terminal":{"kind":"ground","name":"GND"}}
  ]
}
```

- 固定版式时给每个器件加 `position_mm:[x,y]` 和可选的 `rotation`，正 y 向上。物理两点线用 `style:"wires"`，指定折线用 `points_mm` 包括引脚的实际坐标。多点网络支持结点、网络标签、同名端子。`label_islands` 是分段连线再靠同名标签建立连接。
- `terminal.kind` 可选 `label/input/output/bidir/power/ground/bus`。`bus` 仅用于有范围的单个总线引脚，如 `U1.AD[0..15]`，并以原生范围端子收尾；`bus_spines` 可生成多个独立位共用的垂直粗线，例如 `{"x_mm":-25.4,"pins":["U2.A0","U2.A1"]}`。每根引脚要分属一个命名网络并有自己的命名端子，符号的引脚须面向总线。位名写在原生标量分支上，同名位互连，各位之间保持独立。读回不等于已从 CPU 发起总线周期。
- `graphics` 可包含 `{"kind":"line","at":[0,0],"to":[25,0]}` 或 `{"kind":"text","at":[0,8],"height_mm":3,"text":"输入电路"}`。文字用简体中文 Windows 的 GBK 编码。图元与电气网络分别存储，线框不会被误读为导线。回读检查不会替代字体和最终显示检查。
- 仿图时从截图选两个可辨认的标准针脚，以针脚间距标定坐标。使用 `donor` 引用有权使用的本地原工程，或用 `connectors` 描述自绘接口的尺寸和引脚。自绘接口的外观与仿真模型需要分别验证。
- 后端基于本机已有的 Fish for Proteus 0.3.1 及其蓝图路由扩展，本技能增加范围总线原生记录、可编辑说明层、回读验证和离线 Codex 入口。上游来源和保留的许可见 `backend/LICENSE`、`THIRD_PARTY_NOTICES.md`。安装目录不附带 Labcenter 程序或元件库。

## 锁定电气网格与接点

`grid_mm` 使保存后的检查覆盖实际引脚、导线顶点和原生结点。`grid_routes` 在相应网络已声明的前提下固定物理连线。`tee` 接受左、右、分支三个引脚。`cross` 接受四个引脚和交点 `at_mm:[x,y]`。`horizontal_rail` 或 `vertical_rail` 取主干的 y 或 x 坐标 `at_mm`，可加单个 `ground:[x,y]`。截图映射时应把所有电气点转换到同一网格。`paper_mm:[宽,高]` 以毫米定义图纸，避免默认图框裁切。元件的 `label_mm` 可设置 reference、value 等文本相对位置。

8.17 会把软件模型的隐藏电源脚映射到项目电源轨。按模型配置 VCC、VDD、VEE 绑定，不要再将隐藏电源针脚分别强制连到理想电压源。自绘训练箱连接器使用 NULL 模型，仅供接口示意。
