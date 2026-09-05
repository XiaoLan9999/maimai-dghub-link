# maimai DX · DGHub 联动

[English](README.md) | **简体中文**

该项目将 maimai DX 游戏内的实时判定转发到 DGHub，由 DGHub 根据判定等级触发郊狼。

## 架构

```text
Sinmai / MelonLoader
  -> XiaoLanMaiBrdge.dll（只读判定桥接）
  -> http://127.0.0.1:8891/events（本机 SSE）
  -> maimai_link DGHub 插件
  -> DGHub trigger
```

桥接模块使用 Harmony 挂接游戏自己的 `JudgeResultSt.UpdateScore` 判定入口，并用 `Manager.GameScoreList` 补充 DX 分数与达成率。不解析私服请求、模拟器网络包或触摸输入，因此不受大多数 AquaMai 配置和包体网络魔改影响。

## 安装

1. 在 DGHub 中导入 `maimai_link-1.4.10.zip`，然后启用插件。
2. 在插件配置中选择包含 `Sinmai.exe` 的 `Package` 目录；插件会立即只读检测桥接 DLL。
3. 如果启动检查提示缺失或版本较旧，先完全退出游戏，再勾选“确认安装/更新桥接 DLL”。安装成功后该开关会自动关闭。

正常流程不需要用户手动复制 DLL。安全安装器会：

- 默认只检测，不在后台静默写入；
- 在安装前通过 SHA-256 校验内置桥接；
- 将 `XiaoLanMaiBrdge.dll` 安装到 `Package/Mods`，仅在缺少时创建 `XiaoLanMaiBrdge.ini`；
- 更新时保留用户已有的 INI 配置；
- 将被替换的旧文件备份到 `Package/XiaoLanMaiBrdge.backups/<时间戳>`；
- 自动迁移旧 `MaiDGBridge` DLL、INI 和安装标记，随后删除旧文件，确保游戏只加载一个桥接；
- 游戏运行中不创建、覆盖或删除任何桥接文件；确认会保留到退出游戏后执行。

内置桥接 `1.4.18` 会缓存选歌元数据、反射方法和整数索引器，合并倒计时与无限计时状态的对象遍历，将空用户名重试和非选歌界面轮询限制为每秒一次。选歌和判定更新仍保持原有响应速度，以减少歌曲开始前的主线程工作和 Mono 短期对象分配。

自动识别只检查名为 `Sinmai.exe` 的运行进程，不会扫描整块硬盘。完成首次安装后，DGHub 和游戏的启动顺序不限，插件会自动重连。

切换包体时，如果只有一个 `Sinmai.exe` 正在运行，插件会优先采用该进程所在的 `Package` 并更新旧配置路径。DGHub 当前插件接口不支持自定义操作按钮，因此使用会自动复位的确认开关。配置页的“启动检查”会显示 DLL 检测结果，并从 GitHub `XiaoLan9999/maimai-dghub-link` 检查插件版本；发现更新时会给出对应 Release 地址。插件也会保留由兼容程序安装的更高版本 XiaoLanMaiBrdge，避免不同联动程序互相降级覆盖。

如需手动安装，可以从插件 ZIP 的 `payload` 目录提取 `XiaoLanMaiBrdge.dll` 和 `XiaoLanMaiBrdge.ini`，分别复制到 `Package/Mods` 与 `Package`。

默认只启用 1P 的 MISS 触发。GOOD、GREAT、PERFECT、CRITICAL、2P、同帧强度叠加和曲目结束触发都可以在 DGHub 插件配置中单独开启。

### SDEZ 1.66 包体说明

准备好的 SDEZ 1.66 包体使用同级目录中的 `AMDaemon` 运行时，必须通过包体根目录的 `启动.bat`（或 ASCII 别名 `start-166.bat`）启动。不要直接双击 `Package/Sinmai.exe`，否则它没有可连接的 AMDaemon IPC 对端。

该包体必须保留以下同一外置 AMDaemon 运行时的配对文件：

- `Sinmai_Data/Plugins/amdaemon_api.dll`（3,132,928 字节的 API 桥接）
- `Sinmai_Data/Managed/AMDaemon.NET.dll`（183,808 字节的托管包装器）

启动器会检查 `odd` 驱动，先启动 AMDaemon，再启动 Sinmai，并把诊断日志写入 `logs/startup.log`。1.66 已验证可以进入选曲/游玩界面，加载三个插件，连接 DGHub，并通过 `127.0.0.1:8891/events` 发布实时判定数据。

## 桥接配置

`XiaoLanMaiBrdge.ini`：

```ini
Enabled=true
Port=8891
PublishIntervalMs=250
PresenceIntervalMs=1000
```

- 服务只监听 `127.0.0.1`，不会暴露到局域网。
- 如果修改 `Port`，同时修改 DGHub 插件的端点。
- `PublishIntervalMs` 允许范围为 50–5000 毫秒。
- `PresenceIntervalMs` 允许范围为 250–10000 毫秒，用于控制主界面/选歌状态更新。

## VRChat 集成

[maimai-vrchat-osc](https://github.com/XiaoLan9999/maimai-vrchat-osc) 已改为不依赖
DGHub 插件运行时的独立 Windows 软件。OSC 已从本插件完全移除；请在独立软件中
配置 Chatbox。DGHub 仅负责郊狼触发和桥接安装。

## 数据格式

实时判定：

```json
{"event":"counts","status":"PLAYING","player":1,"track":1,"critical":10,"perfect":2,"great":1,"good":0,"miss":1,"combo":8,"dx_score":27,"achievement":97.1234}
```

曲目结束：

```json
{"event":"settle","status":"RESULT","player":1,"track":1,"critical":100,"perfect":2,"great":1,"good":0,"miss":1,"combo":40,"dx_score":300,"achievement":99.1234}
```

主界面和选歌状态：

```json
{"event":"presence","status":"MENU","version":"Ver.CN1.56-B"}
{"event":"presence","status":"SELECTING","version":"Ver.CN1.56-B","remaining":42,"timer_infinite":false,"difficulty":"MASTER","title":"歌曲名"}
```

如果包体提供了曲目会话，实时和结算事件还会包含曲名、Artist、谱面类型、显示
等级、谱面定数、歌曲已播放秒数、歌曲总秒数，以及由时间计算出的 0 到 1 兼容进度。这些字段都是可选的；旧包体或魔改包体读取
失败时会回退到曲目编号和判定计数，不影响基础联动。

## 兼容性

已对以下三个包体的 `Assembly-CSharp.dll` 做成员级检查，并分别完成判定钩子编译验证：

| 包体 | 结果 |
|---|---|
| `SDGB1.50/Package` | 编译兼容 |
| `SDGB1.55-lazyPacker/Package` | 编译兼容、实机端到端验证，主要目标 |
| `SDEZ160/Package` | 编译兼容 |
| `SDEZ1.65/Package`（SDEZ 1.66 更新） | 使用外置 AMDaemon 兼容配对完成运行时端到端验证 |

三个版本均保留以下关键接口：

- `JudgeResultSt.UpdateScore(int, NoteScore.EScoreType, NoteJudge.ETiming)`
- `NoteJudge.ConvertJudge(NoteJudge.ETiming)`
- `GameManager.MusicTrackNumber`
- `GamePlayManager.GetGameScore(int, int)`（补充数据）
- `NotesManager.GetSessionInfo()` 与 `DataManager.GetMusic(int)`（可选曲目元数据）
- `Process.MusicSelectProcess` 与 `MAI2System.SystemConfig`（主界面/选歌状态）

目标 1.55 包体已确认能够实时读取 MISS 等判定、触发 DGHub，并在持续时间结束后恢复设备基线。1.50 与 1.60 已完成编译兼容检查，尚未进行游戏内运行验证。

## 验证与排错

游戏启动后，`Package/MelonLoader/Latest.log` 应出现：

```text
XiaoLanMaiBrdge listening on http://127.0.0.1:8891/events
XiaoLanMaiBrdge judge hook installed
```

也可以在游戏运行时查看事件流：

```powershell
curl.exe -N http://127.0.0.1:8891/events
```

如果提示端口占用，修改 `XiaoLanMaiBrdge.ini` 的 `Port` 以及 DGHub 插件的端点。

## 卸载

先在 DGHub 中移除或停用 `maimai_link`，避免插件重新安装桥接；然后删除 `Package/Mods/XiaoLanMaiBrdge.dll`、`Package/XiaoLanMaiBrdge.ini` 和 `Package/XiaoLanMaiBrdge.dghub.json`。`Package/XiaoLanMaiBrdge.backups` 中的备份可自行保留或删除。模块不修改游戏程序集或 AquaMai 配置。

## 构建

在 Windows PowerShell 中运行：

```powershell
.\build.ps1 -GamePackage "D:\Games\maimai\Package"
```

构建脚本使用系统 .NET Framework C# 编译器，并从指定包体引用 MelonLoader 与 `Assembly-CSharp.dll`，最终生成在 `payload` 中内置桥接的一体化 DGHub ZIP。

## 测试

仓库包含 SSE/WebSocket 端到端测试、只读检测与确认安装/备份/升级测试、GitHub 更新清单校验、发布 ZIP 的结构与哈希检查，以及针对多个包体版本的判定钩子编译检查。

## 许可证

版权所有 (C) 2026 XiaoLan9999。

本项目采用 [GNU General Public License v3.0](LICENSE) 许可证。分发本项目的修改版或衍生版本时，必须依照 GPL-3.0 提供对应源代码。完整条款以许可证正文为准。
