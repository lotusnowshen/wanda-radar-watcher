# Wanda Radar Watcher

这是 [paseo-wanda-radar](https://github.com/lotusnowshen/paseo-wanda-radar) 的可选配套工具，适合需要自动汇总许多工作区进度、或让两台机器共用一份雷达的人。

巡检把工作区结论和面板条目一起写入 `~/.wanda/state/radar-snapshot.json`。配套的[任务雷达主插件](https://github.com/lotusnowshen/paseo-wanda-radar#快速安装)把 4 档实时状态和 6 档巡检结论汇总为 10 档状态，优先显示报错、等待授权、运行中或刚回复。没有有效快照时，主插件回退到 Wanda 的 Markdown 主题。

| 组件 | 做什么 |
| --- | --- |
| 根目录的 Python 脚本 | 每次巡检一轮。通过 macOS 的 launchd 每 60 秒触发，发布统一快照并更新 Wanda 的 `now`、`assistant-radar` 两个记忆主题。 |
| [工作区状态插件](plugins/paseo-workspace-status) | 订阅本地快照并显示工作区徽章。能与实现同一协议的雷达插件协调渲染。 |

## 运行前先了解数据范围

巡检通过 Paseo CLI 枚举活跃工作区和会话，扫描启用的定时绑定。它在各主机上以 SQLite 只读模式读取 `~/.paseo/paseo.db` 中的 `timeline_scopes`、`timeline_rows` 和 `timeline_text`。需要与这三张表兼容的 Paseo 时间线结构。工具合并消息分片，排除已归档、后台、已撤回和 Wanda 助理的正文。同区子会话的进展会触发重新判定。完成时间取实际助理消息时间。

**预览也可能调用模型并产生费用。** 遇到需要模型判断的回复，会把本地主机上已遮盖的最新用户意图片段、助理回复、近期上下文和带时间的旧事项标题交给 OpenCode 配置的模型。远端在传输前执行同样的遮盖。规则可能漏掉敏感信息。请先确认模型提供方适合处理这些内容。随附的分类代理禁用工具和分享。预览输出、记忆和本地状态可能包含任务信息，请勿公开。

## 先在单机跑一轮

准备 Python 3.9 或以上版本，以及能在终端里运行的 `paseo`、`wanda` 和 `opencode`。先确认 Paseo 正在运行，Wanda 的两个主题已经初始化。默认模型取自 `~/.config/opencode/opencode.json` 的 `model` 字段。

`now` 里需要以下三个二级标题，顺序不限，每个只出现一次。

```md
## Handed Off
## Running / Waiting
## Just Completed
```

`assistant-radar` 里需要一个一级标题。可以保留自己的副标题，例如下面这行。

```md
# Assistant Radar — Active Open Threads
```

标题后可以接空格、制表符或短横线、破折号。巡检会原样保留标题。**首次运行前请备份主题和状态目录。** 巡检会替换已接管的条目，清理归档区和已有自动结论的手写旧行，并移除完成区内缺少工作区且无可核对日期或已过期的条目。独立笔记请放在其他标题下。首次迁移会回收已归档的无用缓存，随后按七天保留期清理。目标仍活跃的转交来源会保留。

在仓库根目录预览。首次运行会建立本地缓存目录和锁。预览不会改写记忆或发布徽章。

```sh
python3 wanda-radar-watch.py --preview
```

核对输出后写入一轮。单机无需 SSH 或配置文件。

```sh
python3 wanda-radar-watch.py --apply
```

普通业务回复均经 OpenCode 判断。仅定时任务的明确回执、纯定时就绪说明及单独的 pong 连通回复在本地处理。可按日志的 mode 和 model_calls 核对分类来源。

日志中的 `retry` 统计本轮失败的分类请求。分类器接收具名 JSON，逐卡校验并记录 `reason_code`。同一版消息连续失败两次后退避，收到新消息后再试。元数据更新时间改变不会单独重置退避。

## 快照与状态

每轮以持锁的 `radar-tasks.json` 为缓存，核验两主题版本，发布 `~/.wanda/state/radar-snapshot.json`，随后更新兼容的 `workspace-badges.json`，最后推进 `workspace-synced.json`。每个文件单独原子替换。两台主机可以用 `generation` 对账。SSH 读取失败重试一次，持续失败时本机会保留缺席主机的上次快照，标记 `staleHosts`，暂停写入共享主题和兼容水位。

- `publishedAtMs` 记录发布代的生成时间。`workspaces` 按工作区 ID 索引，包含服务器、会话、徽章、工作区与逐会话水位。`items` 为面板条目，包含完整跳转目标和业务消息时间。
- 本地实时层依次判断运行报错、等待授权、运行中或后台子任务、刚回复待同步。未读完成和心跳不触发异常或运行状态。
- 停稳后依次取待拍板、有异常、等回执、已完成、定时就绪、暂无待办。远期截止日独立保留，进入 24 小时窗口后按待拍板显示。只有日期时按本地日末计算。
- 完成栏只纳入过去 24 小时内每区最新的一条结果。快照保留所有符合条件的结果，`now` 最多收录最新 12 条。

## macOS 每分钟巡检

先确认 `/usr/bin/python3` 满足版本要求，且所需命令在后台可用。以下命令把脚本和分类配置复制到固定目录，加载后立即运行。若同名任务已加载，先用本节末尾的命令停掉它。

```sh
bundle="$HOME/.local/share/wanda-radar"
job="$HOME/Library/LaunchAgents/com.wanda.radar-watch.plist"
mkdir -p "$bundle/classify" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
cp wanda-radar-watch.py "$bundle/"
cp classify/opencode.json "$bundle/classify/"
python3 - "$job" <<'PY'
from pathlib import Path
import plistlib, sys
job = plistlib.loads(Path("examples/com.wanda.radar-watch.plist.example").read_bytes())
for key in ("StandardOutPath", "StandardErrorPath"):
    job[key] = job[key].replace("__HOME__", str(Path.home()))
job["ProgramArguments"] = [arg.replace("__HOME__", str(Path.home())) for arg in job["ProgramArguments"]]
Path(sys.argv[1]).write_bytes(plistlib.dumps(job))
PY
plutil -lint "$job" && launchctl bootstrap "gui/$(id -u)" "$job"
```

同一时间只会运行一轮。日志位于 `~/Library/Logs/com.wanda.radar-watch.log`。停止巡检可运行以下命令。长期停用时也请停用补充插件，以免持续显示旧状态。

```sh
launchctl bootout "gui/$(id -u)/com.wanda.radar-watch"
```

## 可选的双机同步

只在一台机器上启动巡检。另一台机器需要能运行 Python、Paseo 和 Wanda。提前核对 SSH 主机密钥并配置免交互登录。两个记忆主题的初始版本应当一致。

从[配置样例](examples/radar-watch.example.json)中取出「双机」内层对象写入 `~/.wanda/radar-watch.json`。将 `remote_ssh` 换成自己的 SSH 别名，并给两台机器设置不同且固定的标签。留空 `remote_ssh` 即可恢复单机模式。

- 可用 `WANDA_RADAR_CONFIG` 指定其他配置路径。两端身份校验字段可选，实际值只放在本机私有配置里。
- 遇到版本分叉时，正式巡检会尝试运行已有的 `~/.local/bin/wanda-brain-sync.py`，也可以用 `brain_sync_script` 指定路径。若版本仍不一致，巡检会暂停写入，等你处理分叉。
- `opencode_bin`、`classify_dir` 和 `model` 可覆盖程序路径、隔离分类目录和模型。默认读取脚本旁的 `classify/opencode.json`。
- 每轮自动发现启用中的会话定时任务。可用 `schedule_agents` 补充目标。任务最终回复的末尾六个非空行内可写 `雷达结果=完成`、`雷达结果=异常` 或 `雷达结果=已转交 <工作区ID>`。转交时换成同机目标工作区标识，巡检跳过引文、围栏和模板。即使消息未变化也会重新检查同机目标，区分活跃、归档和暂时无法核实，目标稍后出现即可自行恢复。转交成功表示来源任务已交付，目标的业务结果独立判定。

## 按需安装补充插件

先跑通一轮正式巡检，再在使用 Paseo 的机器上从本地目录安装。搭配支持实时行徽章的新版主插件使用。

```sh
paseo plugin install "$PWD/plugins/paseo-workspace-status"
```

补充插件每 3 秒读取本地快照，缺失时回退到旧版主题和兼容状态。与支持 `paseo.wanda.row.v2` 的主插件同时启用时，较新一代优先，代号时间相同由主插件显示。只有一方挂载时由它独立显示。收到首帧后，缺少工作区或成员水位的普通会话显示同步中，Wanda 主助理除外。

## 验证

在仓库根目录运行。Python 测试用临时目录与模拟命令，不读取实际会话。

```sh
python3 -m unittest discover -s tests
cd plugins/paseo-workspace-status
npm ci
npm run typecheck
npm test
npm run build
```

双机部署后请分别比较两份主题和三份发布文件的摘要，并在两端检查插件就绪日志。

采用 [MIT 许可证](LICENSE)。
