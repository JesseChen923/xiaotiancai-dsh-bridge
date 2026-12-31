# 小天才微聊 ↔ DSH 基础桥接

一个独立、可开源的基础原型：通过 ADB + uiautomator2 读取腾讯应用宝电脑版里「小天才」的微聊界面，把新消息转发给 DeepSeek Harness（DSH）的聊天会话，再把 DSH 的文本回复发回同一个聊天。支持两个可配置的直接 DSH 会话，并通过单条 `会话A` / `会话B` 消息切换。

> 这是非官方项目，与腾讯、小天才、DeepSeek、SurfCore 均无隶属关系。请只用于自己有权使用的账号和设备。

## 这个副本包含什么

- `watch_xiaotiancai.py`：轮询微聊列表、读取新消息、调用 DSH、通过界面自动输入并发送回复。
- `dsh_prompt.mjs`：独立的 DSH Web API 客户端。向指定 DSH 会话发送一条 prompt，并等待、读取该会话的最终文本回复。
- `requirements.txt`：Python 界面自动化依赖。
- `tests/`：回复分段函数的离线测试。
- `REMIND.md`：开源版边界、隐私去敏和同步检查清单。

### 不包含

这是**基础转发版**，不依赖 SurfCore，不包含：

- QQ 聊天 / QQ 角色 / QQ 记忆同步；
- QQ 出站镜像和 30 秒撤回逻辑；
- 任何个人 QQ 号、会话 ID、Cookie、Token、聊天记录、截图或运行时状态。

## 功能

- 轮询小天才「微聊」列表，只处理带未读标记且内容发生变化的会话；
- 首次运行先建立基线，不转发历史消息；
- 跳过话费提醒、应用服务号等内置服务会话；
- 把来信发给指定的 DSH 聊天会话，等待该轮完成的最终文本；
- 单独发送 `会话A` 或 `会话B` 时，在 `XTC_SESSION_A` 与 `XTC_SESSION_B` 两个直接 DSH 会话之间切换，自动回复 `已切换至会话A` / `已切换至会话B`，并保存路由状态；
- 通过无障碍接口 `ACTION_SET_TEXT` 给输入框写入文本（支持中文/Emoji），点击「发送」；
- 把回复中常见的 Markdown 粗体/标题/列表及 LaTeX 数学式转换为可读的纯文本（如 `tanθ=对边/邻边`、`√3/3`、`30°`）；
- 回复超过单条上限（默认 100 字符）时自动拆成多条，优先在句序标点处断开；
- 自动发送后回到列表继续监听，避免把自己发出的回复当成新入站消息；
- 自动打开聊天时若新消息被提前标记为已读，会通过“未读消失但预览变化”的规则补收，并用自有发送记录避免把机器人自己的消息当成来信；
- 如果小天才聊天页停在前台，自动按一次返回键回列表；
- 发送过程结束后关闭临时 uiautomator2 服务，让下一轮界面 dump 正常恢复。

## 环境要求

| 项目 | 要求 |
| --- | --- |
| 系统 | Windows（脚本的 ADB/DSH 桌面发现按 Windows 编写） |
| 手机软件 | 腾讯应用宝电脑版 Android 模拟器，已登录小天才 |
| Python | 3.10+（开发时使用 3.12） |
| Node.js | 推荐 24+；回复读取使用内置 `zlib.zstdDecompressSync` |
| DSH | DSH Desktop 正在运行，并有一个专用的 `chat` 模式会话 |

设备相关部分按应用宝模拟器的「小天才」界面编写：辅助显示 display `5`、`com.xtc.watch` 的资源 id、底部键盘切换坐标等。如果换了设备、模拟器或小天才版本，可能需要调整这些常量/坐标。

## 安装

```powershell
cd <本仓库所在目录>
python -m pip install -r requirements.txt
```

`uiautomator2` 第一次连接时会向模拟器安装自己的辅助 APK，请保持 ADB 连接。

## 配置

### 1. 创建两个 DSH 会话（或一个）

在 DSH 里新建普通 `chat` 模式会话，记录 session id（形如 `session-xxxxxxxx-...`）：

- `XTC_SESSION_A`（也兼容 `XTC_DSH_SESSION`）：`会话A` 路由目标；
- `XTC_SESSION_B`：`会话B` 路由目标。如果只用单会话，只配置 A 即可。

桥接会在当前路由指向的**一个会话**里按队列发送每条小天才来信，并读取这一轮最终回复。每个会话都必须预先存在且为 chat 模式，不需要 SurfCore。

### 2. 准备 ADB 和小天才

- 启动应用宝模拟器并登录小天才；
- 确认 `adb devices` 能看到设备（默认 `127.0.0.1:5555`）；
- 把小天才停在「微聊」列表即可；
- 如果 `adb` 不在 PATH，用 `XTC_ADB` 指向它。

### 3. 环境变量

脚本从环境变量读取配置。可在 PowerShell 当前窗口设置，或写进你自己的启动脚本（不要提交真实值）。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `XTC_SESSION_A` / `XTC_DSH_SESSION` | 无 | 会话A 的 DSH 会话 id（默认路由，至少配置一个） |
| `XTC_SESSION_B` | 无 | 会话B 的 DSH 会话 id；未配置时发送 `会话B` 不会切换 |
| `XTC_CONTACT` | `联系人` | 要处理的小天才联系人名称（需改成实际昵称） |
| `XTC_ALLOWED_CONTACTS` | 同 `XTC_CONTACT` | 可选，多个联系人的逗号分隔白名单 |
| `XTC_ADB` | `adb` | `adb.exe` 路径或命令名 |
| `XTC_DEVICE` | `127.0.0.1:5555` | adb 设备序列号 |
| `XTC_POLL_SECONDS` | `0.8` | 列表轮询间隔（秒） |
| `XTC_MAX_CHARS` | `100` | 每条回复最大字符数 |
| `XTC_REPLY_TIMEOUT_MS` | `90000` | 等待 DSH 回复的毫秒数 |
| `NODE_EXECUTABLE` / `DSH_NODE_EXECUTABLE` | `node` | Node 可执行文件路径。用 DSH Desktop 自带 Electron 运行也可以用其可执行文件路径；脚本会设置 `ELECTRON_RUN_AS_NODE=1` |
| `DSH_WEB_URL` | 自动发现本机 DSH | DSH Web/API 地址，如 `http://127.0.0.1:12345` |
| `DSH_HOME` | `%USERPROFILE%\.dsh` | DSH 数据目录（凭据和会话记录） |
| `DSH_COOKIE` / `DSH_LAUNCH_TOKEN` | 自动读取本机凭据 | 可选的手动鉴权覆盖；远程地址请自行配置 |
| `XTC_SESSION_FILE` | 自动查找 | 可选，直接指定该会话的 `session.v4.jsonl.zstd` 路径 |
| `XTC_TIMEZONE` | 系统时区 | 发送给 DSH 的时区名 |

示例（PowerShell）：

```powershell
$env:XTC_CONTACT = "YOUR_CONTACT_NAME"
$env:XTC_SESSION_A = "session-REPLACE_WITH_YOUR_CHAT_SESSION_A"
$env:XTC_SESSION_B = "session-REPLACE_WITH_YOUR_CHAT_SESSION_B"
$env:XTC_ADB = "D:\path\to\adb.exe"
$env:XTC_DEVICE = "127.0.0.1:5555"
$env:DSH_NODE_EXECUTABLE = "node"
python .\watch_xiaotiancai.py
```

也可以直接设置 `DSH_WEB_URL`；如果留空，`dsh_prompt.mjs` 会在 Windows 上枚举监听回环端口的 DSH 进程并探活当前 DSH Desktop 端口。DSH 重启换端口后会自动重新发现。

## 运行

```powershell
cd <本仓库所在目录>
python .\watch_xiaotiancai.py
```

也可以复制 `run.example.ps1` 为 `run.ps1`（已被忽略），填入自己的配置后运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

运行数据默认写在脚本同目录：

- `state.json`：上次看到的列表快照、最后转发/回复信息、去重状态；
- `watcher.log`：收发与错误日志；
- `pydeps/`：可选，本地 pip 依赖目录。

这些都在 `.gitignore` 中，**不要提交真实日志和状态**。

## 独立测试 DSH 客户端

```powershell
$env:XTC_DSH_SESSION = "session-REPLACE_WITH_YOUR_CHAT_SESSION_ID"
$env:DSH_NODE_EXECUTABLE = "node"
'请只回复：基础转发正常。' | & $env:DSH_NODE_EXECUTABLE .\dsh_prompt.mjs
```

成功时输出一行 JSON，例如：

```json
{"ok":true,"accepted":true,"reply":"基础转发正常。"}
```

离线分段测试：

```powershell
python -m unittest discover -s tests -v
```

## 设计说明

```text
小天才微聊列表（未读 / 预览变化）
        │  ADB + uiautomator dump
        ▼
watch_xiaotiancai.py ──UTF-8 prompt──► dsh_prompt.mjs
        ▲                                  │ DSH local Web API
        │                                  ▼
        │                         指定 DSH chat 会话生成回复
        │                                  │ 读取该会话 transcript
        └──── uiautomator2 输入 + 点发送 ◄──┘
```

`dsh_prompt.mjs` 的 DSH 请求格式和本机会话 Cookie 处理参考了 MIT 开源项目 SurfCore 的实现，但本副本只保留纯 prompt 调用路径，运行时不需要 SurfCore。详见 `THIRD_PARTY_NOTICES.md`。

## 已知限制

- 依赖模拟器的辅助功能节点、坐标和 display id；不是官方 API，应用更新后界面可能变化；
- 只解析可访问性文本预览，不支持语音、表情图片内容的完整理解；
- 依赖未读标记和列表预览变化，因此需要小天才界面的对应行为；
- 小天才页面离开「微聊」列表时可能暂停，回到列表后恢复；
- 多联系人时按会话名回发；同名联系人可能歧义；
- 回复分段仅做确定性文本长度切分，不会调用模型总结；markdown 标记按纯文本保留；
- 不保证并发/崩溃下恰好一次投递（状态以本地 JSON 保存）；
- 示例版本面向个人自托管使用，没有多用户隔离、后台服务、安装器或生产级重试策略。

## 隐私与安全

- 公开仓库/截图中不要包含 `state.json`、`watcher.log`、transcript、Cookie、Token、QQ/会话/设备列表等个人数据；
- DSH 凭据文件仅在本机读取，项目不会上传任何数据；
- 使用本桥接意味着脚本能在本机操作用户已登录的小天才会话，请自行评估风险并只在自己设备上运行。

## 许可

本项目采用 MIT License。第三方致谢见 `THIRD_PARTY_NOTICES.md`。
