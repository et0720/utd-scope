---
name: utd-scope
description: 在本机 Windows 工作中需要使用示波器时自动使用。适用于优利德 UNI-T UTD2102CEX 的 USB 连接检查、读取 CH1 电压或屏幕、单次触发、抓取完整波形、测峰值、充放电时间与 CSV 分析。即使只说“读一下示波器”“抓一下波形”“用示波器测一下 C7”也适用。仅讨论原理、仿真或已明确指定其他型号时不启动本机采集。
---

# 优利德 UTD2102CEX

用户要实测时直接使用随附脚本。仅询问协议、原理或离线数据时用相应参考或离线命令。先确认当前台架、通道和探头接点是否与任务相符。连接身份不明时可以读状态，不推断测点。脚本仅访问示波器。被测板的动作、供电及烧录另按当前任务授权执行，绝不从过往的测试授权推断本次可操作。

## 入口

以技能实际路径为准。Windows 64 位 Python，使用 PowerShell，保留路径引号。新采集使用工作区内**尚不存在**的输出目录。一次只运行一个 USB 访问者。

```powershell
$skillDir = Join-Path $HOME '.codex/skills/utd-scope'
$reader = Join-Path $skillDir 'scripts/scope.py'
$record = Join-Path (Get-Location) ("scope-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
python -B -X utf8 $reader read --count 3
```

按任务选择一项。连接或权限受限时按宿主规则申请对应 USB 操作，别擅自装驱动、关闭其他程序。

- `status` 读取设备、CH1 配置、测量源、触发及运行状态。现场仪器 IDN 可能全零，脚本核对 VID/PID、USB 端点和协议长度，报告 blank IDN。多个同型号设备时先确认目标，本适配器只支持索引 0。
- `read --count 3` 同时读状态和当前测量源为 CH1 的平均、最大、最小、峰峰值。电压以 V 输出。触发电平仅是阈值。屏幕设置有变化时重新读状态。
- `screen --out $record` 只保存当前屏幕。已有单次触发停机波形优先使用 `wave --out $record`，不要重新触发覆盖它。运行中也可读取，但屏幕与原始波形未必是同一帧。
- 短暂峰值、充放电和时序优先用下述单次触发。约 0.1 秒一次的 USB 轮询会漏峰。

## 单次捕获

先看 [协议、条件与恢复方法](references/protocol.md)。按测点选择幅度、时基和触发电平，阈值要高于基线噪声，低于预期上升终值。仅在用户要求的测量需要设置单次捕获时调用。以下为约 4 V 供电、CH1 已接 C7、预计约 6 V 的已验证示例，换对象需重选数值。

```powershell
python -B -X utf8 -u $reader single --trigger-v 4.8 --v-div 2 --ms-div 50 --timeout 60 --out $record
```

- 如信号需外部动作产生，使用能持续运行的命令会话，给工具足够超时。读取 `READY` 事件和本轮 `ready.json`，核实进程仍在运行且未超时。只有这时才让用户产生信号，或由已有独立授权的流程执行一次动作。不要对示波器并发开第二个 USB 连接。
- 等待 STOP 后自动导出。超时、断联、漏触发或复测失败都不要自动重发被测设备指令。等待恢复流程结束，比较 `before.json` 和 `restored.json`。不要强制终止采集进程。断电等中断时核对原值，报告任何未还原项。
- 保留 `wave.csv`、`scope.json`、`stats.json`、原始记录与截图。核对峰值、时间跨度、削顶及触发位置。峰值检测模式会保留区间极值，记录点间距不能当作 ADC 物理采样周期。将原始极值、放电前短窗均值、波形估算时间和直接测得的 PWM 分开报告。

## 离线回放和画图

```powershell
python -B -X utf8 "$skillDir/scripts/plot.py" $record
```

由原始数据和图确定起升、下降、回升时刻，按相对记录中心的毫秒数追加 `--edges-ms 起升 下降 回升` 再绘制标注图。脚本用下降前 2 ms 计算均值。只有确实存在三个转折时才使用。画图需 matplotlib。仅有 SDK 导出的 CH1 电压二进制文件时，先用 `export --vol 文件 --ms-div 每格毫秒数 --hp 水平位置 --out $record`，从原记录取时基与水平位置。不能确定时基时只报告电压及点号，不推测时长。
