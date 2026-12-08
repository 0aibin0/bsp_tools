// 统计会话里的 llm/retry 事件（字段：{type, seq, time, data:{failure:{code},delayMs,retry,maxRetries}}）。
// 用法：node session_retry_stats.mjs <file.zstd>

import { zstdDecompressSync } from 'node:zlib';
import { readFileSync } from 'node:fs';

const MAGIC = Buffer.from([0x28, 0xb5, 0x2f, 0xfd]);
const file = process.argv[2];
const buf = readFileSync(file);
const starts = [];
for (let i = buf.indexOf(MAGIC); i >= 0; i = buf.indexOf(MAGIC, i + 4)) starts.push(i);
const parts = [];
for (let k = 0; k < starts.length; k += 1) {
  const end = k + 1 < starts.length ? starts[k + 1] : buf.length;
  try { parts.push(zstdDecompressSync(buf.subarray(starts[k], end)).toString('utf8')); } catch { /* partial */ }
}
const events = parts.join('').split('\n').filter(Boolean)
  .map((l) => { try { return JSON.parse(l); } catch { return null; } })
  .filter((e) => e && typeof e.time === 'number');

const retries = events.filter((e) => e.type === 'llm/retry');
const codes = {};
const retryN = {};
for (const e of retries) {
  const c = e.data?.failure?.code ?? '?';
  codes[c] = (codes[c] || 0) + 1;
  const n = e.data?.retry ?? '?';
  retryN[n] = (retryN[n] || 0) + 1;
}
console.log('retry total:', retries.length);
console.log('codes:', codes);
console.log('retry# (第几次尝试):', retryN);
console.log('policy:', retries[0]?.data?.policyKey);

const ts = retries.map((e) => e.time);
const gaps = [];
for (let i = 1; i < ts.length; i += 1) gaps.push(ts[i] - ts[i - 1]);
gaps.sort((a, b) => a - b);
if (gaps.length) {
  console.log('retry 之间间隔 ms: p50', gaps[Math.floor(gaps.length / 2)], 'p90', gaps[Math.floor(gaps.length * 0.9)], 'max', gaps[gaps.length - 1]);
}

// 每次重试前，最后一个非重试事件距它多久（判断是不是空闲后复用死连接）
const idle = [];
for (let i = 0; i < events.length; i += 1) {
  if (events[i].type !== 'llm/retry') continue;
  let j = i - 1;
  while (j >= 0 && (events[j].type === 'llm/retry' || events[j].type === 'llm/retry-started')) j -= 1;
  if (j >= 0) idle.push({ prev: events[j].type, gap: events[i].time - events[j].time });
}
idle.sort((a, b) => b.gap - a.gap);
console.log('重试前的空闲间隔 top6:', idle.slice(0, 6));
console.log('重试前间隔 >30s 的比例:', idle.filter((x) => x.gap > 30000).length, '/', idle.length);

// 失败发生在流中途还是开头：看同一 step 是否有 assistant/message 或部分输出
const stepOf = (e) => e.data?.step;
const failSteps = new Set(retries.map(stepOf));
let partial = 0;
for (const ev of events) {
  if (ev.type === 'assistant/message' && failSteps.has(ev.data?.step)) partial += 1;
}
console.log('失败 step 上是否已有 assistant/message（部分输出）:', partial);

// 失败尝试的耗时 = retry.time - 对应 step/start.time（判断是"快速连接失败"还是"超时"）
const startAt = new Map();
for (const ev of events) {
  if (ev.type === 'step/start') startAt.set(`${ev.data?.turn}:${ev.data?.step}`, ev.time);
}
const durations = [];
for (const e of retries) {
  const key = `${e.data?.turn}:${e.data?.step}`;
  const t0 = startAt.get(key);
  if (t0) durations.push(e.time - t0);
}
durations.sort((a, b) => a - b);
if (durations.length) {
  const q = (p) => durations[Math.min(durations.length - 1, Math.floor(durations.length * p))];
  console.log('失败尝试耗时 ms: min', durations[0], 'p25', q(0.25), 'p50', q(0.5), 'p75', q(0.75), 'p95', q(0.95), 'max', durations[durations.length - 1]);
  const buckets = { '<1s': 0, '1-5s': 0, '5-20s': 0, '20-60s': 0, '>60s': 0 };
  for (const d of durations) {
    if (d < 1000) buckets['<1s'] += 1;
    else if (d < 5000) buckets['1-5s'] += 1;
    else if (d < 20000) buckets['5-20s'] += 1;
    else if (d < 60000) buckets['20-60s'] += 1;
    else buckets['>60s'] += 1;
  }
  console.log('失败耗时分布:', buckets);
}
