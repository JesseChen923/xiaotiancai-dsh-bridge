#!/usr/bin/env python3
"""Poll Xiaotiancai's micro-chat list over ADB and forward new incoming text to DSH.

Scope:
  * Requires the Xiaotiancai app to remain logged in on the Yingyongbao emulator.
  * Keeps the app on its "微聊" conversation list. If someone leaves a chat
    open, the watcher presses Android Back once to return to the list.
  * Reads accessibility text exposed by uiautomator.
  * Only forwards rows with an unread indicator, skipping built-in service rows.
  * Sends the DSH reply back to the same contact through the app's text input.
  * Writes its baseline/state to state.json and logs to watcher.log.
  * Long replies are sent in chunks of at most 100 characters.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
PYDEPS = HERE / "pydeps"
if PYDEPS.is_dir() and str(PYDEPS) not in sys.path:
    sys.path.insert(0, str(PYDEPS))
_ADB_ENV = os.environ.get("XTC_ADB", "adb")
ADB = Path(shutil.which(_ADB_ENV) or _ADB_ENV)
DEVICE = os.environ.get("XTC_DEVICE", "127.0.0.1:5555")
NODE = os.environ.get("DSH_NODE_EXECUTABLE", os.environ.get("NODE_EXECUTABLE", "node"))
HELPER = HERE / "dsh_prompt.mjs"
STATE_PATH = HERE / "state.json"
LOG_PATH = HERE / "watcher.log"
POLL_SECONDS = float(os.environ.get("XTC_POLL_SECONDS", "0.8"))
MAX_REPLY_CHARS = int(os.environ.get("XTC_MAX_CHARS", "100"))
DUMP_PATH = "/sdcard/xtc_bridge_dump.xml"

SERVICE_CHATS = {
    "应用付费记录", "话费提醒", "消息动态", "应用服务号",
    "文件传输助手", "时光记忆",
}


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(line: str) -> None:
    text = f"[{now()}] {line}"
    try:
        print(text, flush=True)
    except Exception:
        pass
    try:
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(text + "\n")
    except Exception:
        pass


def run(cmd: list[str], *, input_bytes: bytes | None = None, timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, input=input_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=timeout, check=False,
    )


def adb(*args: str, timeout: float = 30) -> subprocess.CompletedProcess:
    return run([str(ADB), *args], timeout=timeout)


def adb_text(*args: str, timeout: float = 30) -> str:
    p = adb(*args, timeout=timeout)
    return p.stdout.decode("utf-8", errors="replace")


def ensure_adb() -> bool:
    try:
        # Do not capture stdout/stderr here: the freshly started adb daemon can
        # inherit those pipes and keep the caller waiting forever on Windows.
        subprocess.run(
            [str(ADB), "start-server"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=15, check=False,
        )
        p = adb("-s", DEVICE, "get-state", timeout=8)
        if p.returncode == 0 and b"device" in p.stdout:
            return True
        log("ADB 未连接，尝试 connect …")
        conn = adb("connect", DEVICE, timeout=10)
        log("adb connect: " + (conn.stdout + conn.stderr).decode("utf-8", "replace").strip())
        deadline = time.time() + 10
        while time.time() < deadline:
            p = adb("-s", DEVICE, "get-state", timeout=8)
            if p.returncode == 0 and b"device" in p.stdout:
                return True
            time.sleep(0.5)
        return False
    except Exception as e:
        log(f"ADB 连接异常: {e}")
        return False


def dump_ui() -> str | None:
    for attempt in (1, 2):
        try:
            adb("-s", DEVICE, "shell", "rm", "-f", DUMP_PATH, timeout=10)
            p = adb("-s", DEVICE, "shell", "uiautomator", "dump", DUMP_PATH, timeout=25)
            out = (p.stdout + p.stderr).decode("utf-8", "replace")
            if "dumped to" not in out and "UI hierchary dumped" not in out:
                log(f"uiautomator dump 失败（第 {attempt} 次）: {out.strip()[:160]}")
                time.sleep(0.7)
                continue
            p = adb("-s", DEVICE, "exec-out", "cat", DUMP_PATH, timeout=15)
            data = p.stdout
            if data and b"<hierarchy" in data:
                return data.decode("utf-8", errors="replace")
            p = adb("-s", DEVICE, "shell", "cat", DUMP_PATH, timeout=15)
            data = p.stdout
            if data and b"<hierarchy" in data:
                return data.decode("utf-8", errors="replace")
            log(f"dump 文件为空（第 {attempt} 次）")
        except Exception as e:
            log(f"dump UI 异常: {e}")
        time.sleep(0.7)
    return None


def bounds_of(node: ET.Element) -> tuple[int, int, int, int]:
    m = re.fullmatch(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", node.get("bounds", "[]"))
    if not m:
        return (0, 0, 0, 0)
    return tuple(int(v) for v in m.groups())  # type: ignore[return-value]


def rid(node: ET.Element) -> str:
    return node.get("resource-id", "").split("/")[-1]


def visible(node: ET.Element) -> bool:
    x1, y1, x2, y2 = bounds_of(node)
    return x2 > x1 and y2 > y1


def parse_list(xml: str) -> dict[str, dict] | None:
    """Parse the micro-chat conversation list. Returns None if not on that screen."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    rows: dict[str, dict] = {}
    for row in root.iter("node"):
        if rid(row) != "cl_dialog":
            continue
        # Only rows laid out in the viewport have useful child text.
        name = time_s = preview = ""
        unread = False
        for n in row.iter("node"):
            key = rid(n)
            txt = n.get("text", "")
            if key == "tv_chat_dialog_name" and not name:
                name = txt
            elif key == "tv_chat_dialog_update_time" and not time_s:
                time_s = txt
            elif key == "tv_chat_dialog_last_msg_content" and not preview:
                preview = txt
            elif key == "rrv_remind_unread" and visible(n):
                unread = True
        if not name:
            continue
        # Invisible off-screen rows have zero bounds on their children; skip them.
        if not any(visible(n) and (n.get("text") or "") for n in row.iter("node")):
            continue
        rows[name] = {"time": time_s, "preview": preview, "unread": unread, "bounds": list(bounds_of(row))}
    return rows if rows else None


def parse_chat(xml: str) -> dict | None:
    """Parse an open chat page. Returns {title, messages:[{sender, body}]} or None."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    title = ""
    messages: list[dict] = []
    for n in root.iter("node"):
        key = rid(n)
        if key == "tv_titleBar_title" and not title:
            title = n.get("text", "")
        elif key == "chat_msg_item_content" and visible(n):
            desc = n.get("content-desc", "")
            text = n.get("text", "")
            sender, body = "", desc or text
            if "发的消息," in desc:
                sender, body = desc.split("发的消息,", 1)
            if not body:
                continue
            messages.append({"sender": sender, "body": body})
    if title and messages:
        return {"title": title, "messages": messages}
    return None


def new_chat_items(old: list[str], new: list[str]) -> list[str]:
    """Return messages appended after the old visible snapshot.

    Handles the common case where the newest message pushes the oldest visible
    row off screen by finding the overlap between old suffix and new prefix.
    """
    if old == new or not new:
        return []
    max_k = min(len(old), len(new))
    for k in range(max_k, 0, -1):
        if old[-k:] == new[:k]:
            return new[k:]
    return [new[-1]] if new[-1] != (old[-1] if old else None) else []


def current_xtc_activity() -> str:
    """Return the active com.xtc.watch activity name, or '' if not foreground."""
    try:
        p = adb("-s", DEVICE, "shell", "dumpsys", "window", "displays", timeout=10)
        out = p.stdout.decode("utf-8", "replace")
        names = re.findall(r"mCurrentFocus=Window\{[^}]*com\.xtc\.watch/([A-Za-z0-9_.]+)", out)
        if names:
            return names[-1].split(".")[-1]
        return ""
    except Exception:
        return ""


def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(state: dict) -> None:
    tmp = STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def deliver_to_dsh(text: str) -> str | None:
    """Send prompt to DSH and return the assistant's reply text, or None on failure."""
    env = os.environ.copy()
    env["ELECTRON_RUN_AS_NODE"] = "1"
    env.setdefault("XTC_REPLY_TIMEOUT_MS", "90000")
    try:
        reply_timeout_ms = int(env.get("XTC_REPLY_TIMEOUT_MS") or 90000)
        p = run([NODE, str(HELPER)], input_bytes=text.encode("utf-8"), timeout=max(30, reply_timeout_ms / 1000 + 25))
        if p.returncode == 0:
            out = p.stdout.decode("utf-8", "replace").strip()
            for line in reversed(out.splitlines()):
                try:
                    obj = json.loads(line)
                    if obj.get("ok") and isinstance(obj.get("reply"), str) and obj["reply"].strip():
                        return obj["reply"].strip()
                except Exception:
                    continue
            log("投递 DSH 成功但未解析到回复: " + out[:300])
            return None
        log("投递 DSH 失败: " + p.stderr.decode("utf-8", "replace").strip()[:400])
        return None
    except Exception as e:
        log(f"投递 DSH 异常: {e}")
        return None


def wait_activity(expected: str, timeout: float = 6.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if current_xtc_activity().endswith(expected):
            return True
        time.sleep(0.3)
    return False


def stop_u2_and_leave_chat(d) -> None:
    """Stop the on-device uiautomator2 server so raw uiautomator dumps work again, then return to list."""
    if d is not None:
        try:
            d.stop_uiautomator()
        except Exception as e:
            log(f"停止 uiautomator2 服务异常: {e}")
        time.sleep(0.5)
    try:
        if current_xtc_activity().endswith("ChatActivity"):
            adb("-s", DEVICE, "shell", "input", "-d", "5", "keyevent", "4", timeout=10)
            wait_activity("XtcHomeActivity", 5)
    except Exception:
        pass


def split_reply(text: str, limit: int = MAX_REPLY_CHARS) -> list[str]:
    """Normalize whitespace and split a reply into <=limit-character chat messages.

    Prefers sentence punctuation, then commas/spaces, and only hard-cuts when
    no reasonably near boundary exists. No content is discarded.
    """
    text = re.sub(r"\s+", " ", str(text)).strip()
    if not text:
        return []
    chunks: list[str] = []
    minimum_boundary = max(1, int(limit * 0.55))
    while len(text) > limit:
        window = text[:limit]
        cut = 0
        for marks in ("。！？!?；;", "，,、：:", " "):
            idx = max(window.rfind(ch) for ch in marks)
            if idx + 1 >= minimum_boundary:
                cut = idx + 1
                break
        if cut <= 0:
            cut = limit
        chunk = text[:cut].strip()
        if chunk:
            chunks.append(chunk)
        text = text[cut:].strip()
    if text:
        chunks.append(text)
    return chunks


def send_reply_to_xiaotiancai(contact: str, bounds: list[int] | None, reply: str) -> bool:
    """Open the contact's chat, send the reply in <=100-character messages, then go back."""
    chunks = split_reply(reply, MAX_REPLY_CHARS)
    if not chunks:
        log("DSH 回复为空，不发送")
        return False
    if not bounds or len(bounds) != 4:
        log(f"发送失败：找不到 {contact} 的会话行坐标")
        return False
    d = None
    try:
        if str(PYDEPS) not in sys.path:
            sys.path.insert(0, str(PYDEPS))
        import uiautomator2 as u2
        x = (int(bounds[0]) + int(bounds[2])) // 2
        y = (int(bounds[1]) + int(bounds[3])) // 2
        log(f"打开与 {contact} 的聊天（点击 {x},{y}）")
        adb("-s", DEVICE, "shell", "input", "-d", "5", "tap", str(x), str(y), timeout=10)
        if not wait_activity("ChatActivity", 6):
            log("发送失败：没有进入聊天页")
            return False
        time.sleep(0.8)
        d = u2.connect(DEVICE)
        dd = d.display(5)
        title = ""
        try:
            title = dd(resourceId="com.xtc.watch:id/tv_titleBar_title").get_text() or ""
        except Exception:
            pass
        if title and title.strip() not in contact and contact not in title:
            log(f"发送中止：当前聊天标题为 {title!r}，目标为 {contact!r}")
            stop_u2_and_leave_chat(d)
            return False
        field_selector = dd(resourceId="com.xtc.watch:id/et_chat_text_content")
        if not field_selector.exists:
            # Voice mode: tap the keyboard icon at bottom-left once to switch to text.
            log("当前是语音输入模式，切换到文字输入")
            adb("-s", DEVICE, "shell", "input", "-d", "5", "tap", "43", "1231", timeout=10)
            time.sleep(1.0)
            field_selector = dd(resourceId="com.xtc.watch:id/et_chat_text_content")
        if not field_selector.exists:
            log("发送失败：找不到文字输入框")
            stop_u2_and_leave_chat(d)
            return False
        log(f"回复共 {len(reply.strip())} 字，将拆成 {len(chunks)} 条发送（每条最多 {MAX_REPLY_CHARS} 字）")
        sent_count = 0
        for idx, chunk in enumerate(chunks, 1):
            log(f"发送第 {idx}/{len(chunks)} 段（{len(chunk)} 字）")
            # Replace any leftover draft/placeholder with this chunk's text.
            try:
                dd.send_keys(chunk)
            except Exception as e:
                log(f"输入文字异常: {e}")
            time.sleep(0.6)
            actual = field_selector.get_text() or ""
            if actual.strip() != chunk:
                log(f"输入校验不一致，实际={actual!r}")
                try:
                    field_selector.clear_text()
                    dd.send_keys(chunk)
                    time.sleep(0.5)
                    actual = field_selector.get_text() or ""
                except Exception as e:
                    log(f"重试输入异常: {e}")
            if actual.strip() != chunk:
                log(f"发送中止：第 {idx} 段未能正确写入输入框")
                break
            btn = dd(text="发送")
            if not btn.exists:
                log(f"发送失败：第 {idx} 段找不到发送按钮")
                break
            btn.click()
            time.sleep(0.7)
            deadline = time.time() + 4.0
            after = ""
            while time.time() < deadline:
                after = field_selector.get_text() or ""
                if "发送文字" in after or after.strip() == "":
                    break
                time.sleep(0.25)
            hierarchy = dd.dump_hierarchy() or ""
            cleared = "发送文字" in after or after.strip() == ""
            marker = chunk[:min(20, len(chunk))]
            if not cleared or marker not in hierarchy:
                log(f"第 {idx} 段发送后校验失败：输入框={after!r}")
                break
            sent_count += 1
            log(f"第 {idx}/{len(chunks)} 段发送成功")
            time.sleep(0.45)
        sent_ok = sent_count == len(chunks)
        if sent_ok:
            log(f"已用 DSH 回复发给 {contact}，共 {sent_count} 条")
        else:
            log(f"分段发送未完成：已成功 {sent_count}/{len(chunks)} 条")
        stop_u2_and_leave_chat(d)
        return sent_ok
    except Exception as e:
        log(f"发送回复异常: {e}")
        stop_u2_and_leave_chat(d)
        return False


def forward_list_changes(state: dict, rows: dict[str, dict]) -> bool:
    """Forward changed unread human conversations from the list view."""
    previous = state.get("list_snapshot") or {}
    for name, cur in rows.items():
        old = previous.get(name)
        changed = (
            old is None
            or old.get("preview") != cur.get("preview")
            or old.get("time") != cur.get("time")
            or old.get("unread") != cur.get("unread")
        )
        if name in SERVICE_CHATS or not (cur.get("unread") and changed):
            continue
        text = (
            "【小天才来信】\n"
            f"发信人：{name}\n"
            f"时间：{cur.get('time') or '未知'}\n"
            f"内容：{cur.get('preview') or '（无文本预览）'}\n\n"
            "请直接回复来信人。只输出要发送的回复正文，不要加引号、前缀、解释或署名。"
        )
        log(f"列表检测到新消息 {name}: {cur.get('preview')!r}")
        reply = deliver_to_dsh(text)
        if reply is None:
            return False
        state["last_forwarded"] = {"name": name, "time": cur.get("time"), "text": cur.get("preview"), "at": now()}
        log("已投递到 DSH")
        log(f"DSH 回复: {reply!r}")
        state["last_dsh_reply"] = {"name": name, "reply": reply, "at": now()}
        save_state(state)
        if send_reply_to_xiaotiancai(name, cur.get("bounds"), reply):
            state["last_outgoing"] = {
                "name": name,
                "text": reply,
                "parts": len(split_reply(reply, MAX_REPLY_CHARS)),
                "at": now(),
            }
            state["mode"] = "list"
            state["list_snapshot"] = None  # force fresh baseline after returning to list
            save_state(state)
            return True
        # Avoid invoking DSH repeatedly for the same message if outbound failed.
        state["last_send_error"] = {"name": name, "reply": reply, "at": now()}
        state["list_snapshot"] = rows
        save_state(state)
        return True
    state["list_snapshot"] = rows
    save_state(state)
    return True


def forward_chat_changes(state: dict, chat: dict) -> bool:
    """Forward incoming message bubbles appended on an open chat page."""
    snap = state.get("chat_snapshot") or {}
    old_messages = snap.get("messages", [])
    new_messages = [f"{m['sender']}|{m['body']}" for m in chat["messages"]]
    if snap.get("title") != chat["title"]:
        state["chat_snapshot"] = {"title": chat["title"], "messages": new_messages}
        save_state(state)
        log(f"记录聊天页基线：{chat['title']}（{len(new_messages)} 条可见消息）")
        return True
    added = new_chat_items(old_messages, new_messages)
    if not added:
        return True
    for m in chat["messages"][len(new_messages) - len(added):]:
        sender, body = m.get("sender", ""), m.get("body", "")
        # Messages sent by the parent from this PC start with "我"; only forward incoming.
        if sender in ("我", "自己") or sender.startswith("我"):
            continue
        from_name = sender or chat["title"]
        content = body
        if body.startswith("表情"):
            content = "[表情] " + body[2:]
        text = (
            "【小天才消息】\n"
            f"来自：{from_name}\n"
            f"时间：{datetime.now().strftime('%H:%M')}\n"
            f"内容：{content}"
        )
        log(f"聊天页检测到新消息 {from_name}: {body!r}")
        reply = deliver_to_dsh(text)
        if reply is None:
            return False
        state["last_forwarded"] = {"name": from_name, "text": body, "at": now()}
        log("已投递到 DSH")
    state["chat_snapshot"] = {"title": chat["title"], "messages": new_messages}
    save_state(state)
    return True


def main() -> int:
    log(f"小天才消息监听启动；ADB={ADB} 设备={DEVICE}")
    if not ADB.exists():
        log("找不到 adb.exe")
        return 2
    state = load_state()
    last_mode: str | None = None
    fail_count = 0
    offscreen_logged = False
    while True:
        try:
            if not ensure_adb():
                fail_count += 1
                if fail_count == 1 or fail_count % 20 == 0:
                    log("ADB 不可用，稍后重试")
                time.sleep(POLL_SECONDS)
                continue
            # Keep polling the conversation list: it is stable under uiautomator.
            # An open chat page (with animated stickers) can stall accessibility
            # idle detection, so press Back once to leave it when noticed.
            activity = current_xtc_activity()
            if activity.endswith("ChatActivity"):
                log("检测到聊天页仍在前台，按一次返回键回到微聊列表")
                adb("-s", DEVICE, "shell", "input", "-d", "5", "keyevent", "4", timeout=10)
                time.sleep(1.5)
                continue
            if not activity.endswith("XtcHomeActivity"):
                if not offscreen_logged:
                    log(f"小天才主界面不在前台（当前 activity={activity or '未知'}），等待回到微聊列表")
                    offscreen_logged = True
                time.sleep(POLL_SECONDS)
                continue
            offscreen_logged = False
            xml = dump_ui()
            if not xml:
                time.sleep(POLL_SECONDS)
                continue
            rows = parse_list(xml)
            if rows is not None:
                mode, label = "list", "微聊会话列表"
            else:
                if last_mode is not None:
                    log("当前不在微聊列表（可能在搜索或其他页面），暂停检测")
                last_mode = None
                time.sleep(POLL_SECONDS)
                continue
            if mode != last_mode:
                last_mode = mode
                log(f"已定位界面：{label}")
            if state.get("mode") != mode or state.get("list_snapshot") is None:
                # First poll: establish a baseline, never forward old messages.
                state["mode"] = mode
                state["list_snapshot"] = rows
                log("记录列表基线；不转发历史消息")
                save_state(state)
                time.sleep(POLL_SECONDS)
                continue
            ok = forward_list_changes(state, rows)
            if not ok:
                time.sleep(2.0)
                continue
            fail_count = 0
        except KeyboardInterrupt:
            log("收到中断，监听结束")
            return 0
        except Exception as e:
            fail_count += 1
            if fail_count <= 3 or fail_count % 20 == 0:
                log(f"轮询异常: {e}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
