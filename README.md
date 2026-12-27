# Wanda Radar Watcher

这是 [paseo-wanda-radar](https://github.com/current1990/paseo-wanda-radar) 的可选配套工具，适合需要自动汇总许多工作区进度、或让两台机器共用一份雷达的人。

**只想看已纳管工作区的实时状态，装主插件就够了。** 主插件会显示运行、后台子任务、异常和等待授权。开启这里的巡检后，普通工作区也会纳入扫描范围。

| 组件 | 做什么 |
| --- | --- |
| 根目录的 Python 脚本 | 每次巡检一轮。通过 macOS 的 launchd 每 60 秒触发，更新 Wanda 的 `now`、`assistant-radar` 两个记忆主题。 |
| [工作区状态插件](plugins/paseo-workspace-status) | 可选。补上主插件留空的工作区，显示「刚回复 · 同步摘要中」「已完成」「等待外部结果」「暂无明确任务」等。 |

## 运行前先了解数据范围

巡检会读取参与机器上的 Paseo 工作区、会话日志和定时任务。它跳过归档和隐藏的后台会话，排除 Wanda 助理与同工作区子会话，只对有变化且已停下来的主会话做摘要。失败的会话保留旧结果，下轮重试。

**预览也可能调用模型并产生费用。** 分类时会把经过规则遮盖的助理回复片段和相关旧事项发给 OpenCode 配置的模型。规则可能漏掉敏感信息。请先确认模型提供方适合处理这些内容。随附的分类代理禁用工具和分享。预览输出、记忆和本地状态可能包含任务信息，请勿公开。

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

标题后可以接空格、制表符或短横线、破折号。巡检会原样保留标题。它只清理带本工具巡检尾标、且本轮已成功扫描该主机的失效工作区行。手写行和未扫描主机的行会保留。

在仓库根目录预览。首次运行会建立本地缓存目录和锁。预览不会改写记忆或发布徽章。

```sh
python3 wanda-radar-watch.py --preview
```

核对输出后写入一轮。单机无需 SSH 或配置文件。

```sh
python3 wanda-radar-watch.py --apply
```

留意输出中的 `retry` 数字，它表示本轮需要重试的会话数。写入时会检查主题版本并回读验证。徽章和同步时间分别保存在 `~/.wanda/state/workspace-badges.json` 与 `~/.wanda/state/workspace-synced.json`，同步时间最后发布。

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
- 每轮自动发现启用中的会话定时任务。可用 `schedule_agents` 补充目标。任务最终回复的最后一个非空行可写 `雷达结果=完成`、`雷达结果=异常` 或 `雷达结果=已转交 wks_example`。转交时换成同机目标工作区标识，巡检会继续核实下游执行结果。

## 按需安装补充插件

先跑通一轮正式巡检，再在使用 Paseo 的机器上从本地目录安装。搭配支持实时行徽章的新版主插件使用。

```sh
paseo plugin install "$PWD/plugins/paseo-workspace-status"
```

主插件在活跃摘要行上始终优先，刚回复时也保留该行的主徽章。只有完成记录或远期待办的工作区在运行、异常和等待授权时也由主插件显示。补充插件每 3 秒检查本地状态，通过读取两个记忆主题和实时状态判断归属，在主插件空出的位置显示同步进度或兜底结果。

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

如果本机还有已安装依赖的新版主插件源码，可在补充插件目录设置 `RADAR_SOURCE` 为其绝对路径再跑 `npm test`，额外检查两个插件的指针解析和异步刷新顺序。

采用 [MIT 许可证](LICENSE)。
