// 打印会话里第一次 llm/retry 前后的事件原文，用来看 attempt 事件里有没有更细的传输错误。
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
  .filter(Boolean);
const i = events.findIndex((e) => e.type === 'llm/retry');
console.log('first retry at line', i, 'of', events.length);
for (const ev of events.slice(Math.max(0, i - 4), i + 4)) {
  console.log('-'.repeat(60));
  console.log(JSON.stringify(ev).slice(0, 900));
}
