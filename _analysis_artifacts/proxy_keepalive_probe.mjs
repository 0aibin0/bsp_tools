// 复现「复用代理 keep-alive 连接 → 连接被对端关闭」的 TRANSPORT 错误。
// 做法：同一个 undici ProxyAgent 连接池里，先发一次请求，空闲 N 秒再发第二次，
// 看第二次是否在毫秒级失败（ECONNRESET / other side closed）。
//
// 用法：node proxy_keepalive_probe.mjs [空闲秒数,逗号分隔]
//       默认 5,15,30,60

const NODE_MODULES = 'C:/Users/J6001589/.dsh/profiles/desktop/node_modules';
const { ProxyAgent, fetch: undiciFetch } = await import('file:///' + NODE_MODULES + '/undici/index.js');

const PROXY = 'http://10.71.251.52:3128';
const URL = 'https://opencode.ai/inference/go/v1/models';
const waits = (process.argv[2] || '5,15,30,60').split(',').map(Number);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function call(agent, label) {
  const t0 = Date.now();
  try {
    const res = await undiciFetch(URL, { dispatcher: agent, headers: { 'user-agent': 'dsh-probe' } });
    const body = await res.text();
    return { label, status: res.status, ms: Date.now() - t0, bytes: body.length };
  } catch (err) {
    let cause = err?.cause;
    const chain = [];
    for (let i = 0; i < 4 && cause; i += 1) { chain.push(`${cause.name || ''} ${cause.code || ''}`.trim()); cause = cause.cause; }
    return { label, status: 0, ms: Date.now() - t0, error: err?.message, cause: chain.join(' <- ') };
  }
}

for (const seconds of waits) {
  const agent = new ProxyAgent({ uri: PROXY, keepAliveTimeout: 10 * 60 * 1000 });
  const first = await call(agent, `wait ${seconds}s / first`);
  await sleep(seconds * 1000);
  const second = await call(agent, `wait ${seconds}s / second after idle`);
  console.log(JSON.stringify(first));
  console.log(JSON.stringify(second));
  await agent.close();
}
