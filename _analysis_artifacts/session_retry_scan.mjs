// 解压 DSH 会话日志（session.v4.jsonl.zstd）并统计 / 打印重试事件。
// 用途：确认「已重试模型请求 (n/5)」到底是什么失败码触发的（TIMEOUT / TRANSPORT /
// SERVER / RATE_LIMIT / EMPTY_RESPONSE）。
//
// 用法：
//   node session_retry_scan.mjs                 # 取最近修改的会话
//   node session_retry_scan.mjs <file.zstd>

import { zstdDecompressSync } from 'node:zlib';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { homedir } from 'node:os';

const SESSIONS = join(homedir(), '.dsh', 'sessions');

function newestSessionFile() {
  const out = [];
  for (const dir of readdirSync(SESSIONS)) {
    const fp = join(SESSIONS, dir);
    let st;
    try { st = statSync(fp); } catch { continue; }
    if (!st.isDirectory()) continue;
    for (const sid of readdirSync(fp)) {
      const f = join(fp, sid, 'session.v4.jsonl.zstd');
      try { out.push([statSync(f).mtimeMs, f]); } catch { /* skip */ }
    }
  }
  out.sort((a, b) => b[0] - a[0]);
  return out.length ? out[0][1] : null;
}

const MAGIC = Buffer.from([0x28, 0xb5, 0x2f, 0xfd]);

function decompress(file) {
  // 追加式日志 = 多个独立 zstd 帧首尾相接；按 magic 切帧逐段解压。
  const buf = readFileSync(file);
  const starts = [];
  let i = buf.indexOf(MAGIC, 0);
  while (i >= 0) {
    starts.push(i);
    i = buf.indexOf(MAGIC, i + 4);
  }
  if (!starts.length) return '';
  const parts = [];
  for (let k = 0; k < starts.length; k += 1) {
    const end = k + 1 < starts.length ? starts[k + 1] : buf.length;
    try {
      parts.push(zstdDecompressSync(buf.subarray(starts[k], end)).toString('utf8'));
    } catch {
      // 尾部不完整帧（文件正在追加）忽略
    }
  }
  return parts.join('');
}

const file = process.argv[2] || newestSessionFile();
if (!file) throw new Error('no session file');
const text = await decompress(file);
const lines = text.split('\n').filter((l) => l.trim());
const types = new Map();
const retries = [];
const errors = [];
for (const line of lines) {
  let ev;
  try { ev = JSON.parse(line); } catch { continue; }
  const t = ev.type || ev.kind || '?';
  types.set(t, (types.get(t) || 0) + 1);
  const blob = JSON.stringify(ev);
  if (t.includes('retry') || blob.includes('"llm/retry')) retries.push(ev);
  if (/request-error|llm\/error|stream-error/i.test(t)) errors.push(ev);
}
console.log('file:', file);
console.log('lines:', lines.length);
console.log('types:', [...types.entries()].sort((a, b) => b[1] - a[1]).slice(0, 15));
console.log('retry events:', retries.length);
for (const ev of retries.slice(-12)) {
  const f = ev.failure || ev.data?.failure || ev.payload?.failure || {};
  console.log(JSON.stringify({
    type: ev.type,
    at: ev.at || ev.time || ev.timestamp,
    code: f.code || ev.code,
    message: (f.message || ev.message || '').slice(0, 180),
    attempt: ev.attempt ?? ev.data?.attempt,
    delayMs: ev.delayMs ?? ev.data?.delayMs ?? ev.backoffMs,
  }));
}
if (errors.length) {
  console.log('error-ish events:', errors.length);
  for (const ev of errors.slice(-5)) console.log(JSON.stringify(ev).slice(0, 400));
}
