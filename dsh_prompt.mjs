#!/usr/bin/env node
// Deliver one UTF-8 text prompt to a dedicated DSH chat session and wait for
// the assistant's final text reply. Standalone: only Node.js built-ins are used.
//
// Environment (all optional except XTC_DSH_SESSION unless auto-detected):
//   XTC_DSH_SESSION / XTC_SESSION_FILE / DSH_HOME
//   DSH_WEB_URL (otherwise auto-discover a local DSH Desktop loopback port)
//   DSH_COOKIE or DSH_LAUNCH_TOKEN (otherwise mint a local browser cookie from
//   $DSH_HOME/.credentials.yaml)
//   XTC_REPLY_TIMEOUT_MS (default 90000), XTC_TIMEZONE
//
// The DSH request/auth wiring is based on SurfCore (MIT, Derpyu520 and
// qq-bridge / QSH contributors); this copy is reduced to the plain prompt path
// and has no Surfcore runtime or module dependency.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import zlib from 'node:zlib';
import { createHash, createHmac, randomUUID } from 'node:crypto';
import { execFileSync } from 'node:child_process';

const DSH_HOME = process.env.DSH_HOME || path.join(os.homedir(), '.dsh');
const SESSION_ID = (process.env.XTC_DSH_SESSION || '').trim();
const TIMEOUT_MS = Number(process.env.XTC_REPLY_TIMEOUT_MS || 90000);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

let promptText = '';
for await (const chunk of process.stdin) promptText += chunk;
promptText = promptText.trim();
if (!promptText) {
  console.error('empty prompt');
  process.exit(2);
}
if (!SESSION_ID && !process.env.XTC_SESSION_FILE) {
  console.error('XTC_DSH_SESSION (the dedicated DSH chat session id) is required');
  process.exit(2);
}

const base64url = (buf) => Buffer.from(buf).toString('base64')
  .replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '');

function readBrowserSessionSecret() {
  try {
    const text = fs.readFileSync(path.join(DSH_HOME, '.credentials.yaml'), 'utf8');
    const lines = text.split(/\r?\n/);
    const start = lines.findIndex((line) => line.trim() === 'client-connection/browser-session:');
    if (start < 0) return null;
    const block = [];
    for (let i = start + 1; i < lines.length; i++) {
      const line = lines[i];
      if (line.trim() && !/^\s+/.test(line)) break;
      if (line.trim() && /^ {0,2}\S/.test(line)) break;
      block.push(line);
    }
    const body = block.join('\n');
    if (!/kind:\s*grant\b/.test(body) || !/version:\s*1\b/.test(body)) return null;
    const match = body.match(/^\s*secret:\s*['"]?([A-Za-z0-9_-]+)['"]?\s*$/m);
    if (!match) return null;
    const decoded = Buffer.from(match[1].replaceAll('-', '+').replaceAll('_', '/'), 'base64');
    return decoded.byteLength === 32 ? decoded : null;
  } catch {
    return null;
  }
}

function mintBrowserCookie(baseUrl, secret) {
  const authority = new URL(baseUrl).host;
  if (!authority) throw new Error('DSH_WEB_URL has no authority');
  const now = Date.now();
  const payload = base64url(Buffer.from(JSON.stringify({
    version: 1, authority, issuedAt: now, expiresAt: now + 60 * 60 * 1000,
  }), 'utf8'));
  const signature = base64url(createHmac('sha256', secret).update(payload).digest());
  const name = 'dsh-auth-' + base64url(createHash('sha256').update(authority).digest());
  return `${name}=v1.${payload}.${signature}`;
}

function readLaunchToken() {
  if (process.env.DSH_LAUNCH_TOKEN) return process.env.DSH_LAUNCH_TOKEN;
  for (const dir of [path.join(DSH_HOME, 'logs'), path.join(DSH_HOME, 'guard', 'logs')]) {
    let files = [];
    try {
      files = fs.readdirSync(dir)
        .filter((name) => /^server-.*\.(?:out\.)?log$/.test(name))
        .map((name) => ({ name, mtime: fs.statSync(path.join(dir, name)).mtimeMs }))
        .sort((a, b) => b.mtime - a.mtime);
    } catch { continue; }
    for (const { name } of files) {
      try {
        const match = fs.readFileSync(path.join(dir, name), 'utf8').match(/[?&]token=([A-Za-z0-9_-]+)/);
        if (match) return match[1];
      } catch {}
    }
  }
  return '';
}

async function authCookie(baseUrl) {
  if (process.env.DSH_COOKIE) return process.env.DSH_COOKIE;
  const secret = readBrowserSessionSecret();
  if (secret && /^https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/i.test(baseUrl)) {
    return mintBrowserCookie(baseUrl, secret);
  }
  const token = readLaunchToken();
  if (token) {
    const url = new URL(baseUrl);
    url.searchParams.set('token', token);
    const response = await fetch(url, { redirect: 'manual', signal: AbortSignal.timeout(15000) });
    const setCookie = response.headers.get('set-cookie');
    await response.body?.cancel();
    if (setCookie) return setCookie.split(';')[0];
  }
  throw new Error('无法取得 DSH 登录凭据：请使用本机 DSH Desktop，或设置 DSH_COOKIE / DSH_LAUNCH_TOKEN');
}

async function probe(baseUrl) {
  try {
    const res = await fetch(`${baseUrl}/api/status`, { signal: AbortSignal.timeout(1500) });
    if (res.status === 401) return true;
    if (res.status === 200) {
      const body = await res.json().catch(() => null);
      return Boolean(body && typeof body === 'object' && ('sessions' in body || 'latestEventCursor' in body || 'modelConnection' in body));
    }
  } catch {}
  return false;
}

async function discoverLocalDsh() {
  if (process.platform !== 'win32') return '';
  let net = '', tasks = '';
  try {
    net = execFileSync('netstat', ['-ano', '-p', 'TCP'], { encoding: 'utf8', windowsHide: true });
    tasks = execFileSync('tasklist', ['/fo', 'csv', '/nh'], { encoding: 'utf8', windowsHide: true });
  } catch { return ''; }
  const names = new Map();
  for (const line of tasks.split(/\r?\n/)) {
    const m = line.match(/^"([^"]+)","(\d+)"/);
    if (m) names.set(m[2], m[1]);
  }
  const ports = [];
  for (const line of net.split(/\r?\n/)) {
    if (!line.includes('LISTENING')) continue;
    const cols = line.trim().split(/\s+/);
    const local = cols[1] || '', pid = cols[4] || '';
    if (!/^127\.0\.0\.1:\d+$/.test(local)) continue;
    if (!/harness|dsh/i.test(names.get(pid) || '')) continue;
    const port = Number(local.split(':').pop());
    if (!ports.includes(port)) ports.push(port);
  }
  for (const port of ports) {
    const base = `http://127.0.0.1:${port}`;
    if (await probe(base)) return base;
  }
  return '';
}

let baseUrl = (process.env.DSH_WEB_URL || '').replace(/\/+$/, '');
if (!baseUrl || !(await probe(baseUrl))) baseUrl = await discoverLocalDsh();
if (!baseUrl) {
  console.error('找不到正在运行的 DSH；请设置 DSH_WEB_URL（例如 http://127.0.0.1:63303）');
  process.exit(2);
}

function findSessionFile(sessionId) {
  if (process.env.XTC_SESSION_FILE) return process.env.XTC_SESSION_FILE;
  const root = path.join(DSH_HOME, 'sessions');
  try {
    for (const entry of fs.readdirSync(root, { withFileTypes: true })) {
      if (!entry.isDirectory()) continue;
      const file = path.join(root, entry.name, sessionId, 'session.v4.jsonl.zstd');
      if (fs.existsSync(file)) return file;
    }
  } catch {}
  return '';
}

try {
  const cookie = await authCookie(baseUrl);
  const requestId = randomUUID();
  const timeZone = process.env.XTC_TIMEZONE || Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Shanghai';
  const envelope = {
    type: 'client-request',
    rpcId: randomUUID(),
    method: 'session/prompt',
    payload: { args: { request: {
      sessionId: SESSION_ID,
      mode: 'queue',
      content: [{ type: 'text', text: promptText }],
      clientTimeZone: timeZone,
      requestId,
    } } },
  };
  const response = await fetch(`${baseUrl}/api/session/prompt`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', cookie },
    body: JSON.stringify(envelope),
    signal: AbortSignal.timeout(30000),
  });
  const full = await response.json().catch(() => null);
  if (!response.ok || full?.type !== 'server-response' || full?.rpcId !== envelope.rpcId || !full?.result?.ok) {
    console.error(`DSH prompt failed: HTTP ${response.status} ${JSON.stringify(full?.result ?? full ?? null).slice(0, 500)}`);
    process.exit(1);
  }

  const transcript = findSessionFile(SESSION_ID);
  if (!transcript) throw new Error('找不到当前会话的 transcript 文件，请设置 XTC_SESSION_FILE');
  const deadline = Date.now() + TIMEOUT_MS;
  let reply = '';
  while (Date.now() < deadline) {
    try {
      const raw = zlib.zstdDecompressSync(fs.readFileSync(transcript)).toString('utf8');
      const events = raw.split(/\r?\n/).filter(Boolean).map((line) => JSON.parse(line));
      const userEvent = events.find((e) => e.type === 'user/message' && e.data?.source?.rpcId === requestId);
      if (userEvent) {
        let finalText = '';
        let ended = false;
        for (const e of events) {
          if (e.seq <= userEvent.seq) continue;
          if (e.type === 'assistant/message') {
            const blocks = e.data?.message?.content || [];
            if (blocks.some((b) => b && String(b.type || '').includes('tool'))) continue;
            const bits = blocks.filter((b) => b && b.type === 'text' && typeof b.text === 'string').map((b) => b.text).join('');
            if (bits.trim()) finalText = bits;
          } else if (e.type === 'turn/end') {
            ended = true;
            break;
          }
        }
        if (ended) { reply = finalText.trim(); break; }
      }
    } catch {
      // zstd transcript is rewritten as it appends; retry.
    }
    await sleep(250);
  }
  if (!reply) {
    console.error('reply_timeout');
    process.exit(3);
  }
  console.log(JSON.stringify({ ok: true, accepted: true, reply }));
  process.exit(0);
} catch (error) {
  console.error(error?.message || String(error));
  process.exit(1);
}
