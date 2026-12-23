# utd-scope

用于优利德 UNI-T UTD2102CEX 的 Codex Skill，支持 USB 读取 CH1、截图、单次触发和波形离线分析。

## 使用准备

将仓库克隆到 `$HOME\.codex\skills\utd-scope`。在线采集需要 Windows x64、64 位 Python、WCH CH375 驱动和 CH375DLL64.DLL。仓库不包含二进制库。请从有权使用的本地安装中将匹配的 `uci.dll` 和专用 `libusb0.dll` 适配器放入仓库根目录下的 `assets` 文件夹。脚本会核对两者的 SHA-256，预期值见 [scope.py](scripts/scope.py)。

在仓库根目录运行以下命令查看帮助。

```powershell
python -B -X utf8 scripts/scope.py --help
python -B -X utf8 scripts/plot.py --help
```

离线绘图需要 matplotlib。连接仪器前请阅读 [操作说明](SKILL.md) 和 [协议与恢复方法](references/protocol.md)。单次触发会覆盖原有波形，请提前保存。
