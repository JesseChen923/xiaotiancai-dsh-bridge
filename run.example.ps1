# Copy this file to run.ps1, edit the placeholders, then:
#   powershell -ExecutionPolicy Bypass -File .\run.ps1
# Keep real IDs/tokens out of git (run.ps1 is ignored).
$env:XTC_CONTACT = "YOUR_CONTACT_NAME"           # 小天才微聊里的联系人名称
$env:XTC_SESSION_A = "session-REPLACE_WITH_YOUR_DSH_CHAT_SESSION_A"
$env:XTC_SESSION_B = "session-REPLACE_WITH_YOUR_DSH_CHAT_SESSION_B"  # 可选；只用单会话时留空
$env:XTC_ADB = "adb"                    # or "D:\path\to\adb.exe"
$env:XTC_DEVICE = "127.0.0.1:5555"        # `adb devices` 显示的设备
$env:NODE_EXECUTABLE = "node"            # Node 24+，或 DSH Desktop 自带可执行文件
$env:XTC_MAX_CHARS = "100"
$env:XTC_POLL_SECONDS = "0.8"
# $env:DSH_WEB_URL = "http://127.0.0.1:12345"  # 可选；不填则自动发现本机 DSH

Set-Location $PSScriptRoot
python -u .\watch_xiaotiancai.py
