# DSH 模型请求反复重试 —— 是不是 10.71.251.52 代理的问题

日期：2026-12-04（15:00 修正版）
**上一版判断有误**：当时以为用的是 `dsh-opencode-bridge` 的免费通道（按出口 IP 限流）。
实际用户用的是**付费的 OpenCode Go API**，且该插件已经卸载。本版按真实链路重查。

## 1. 真实链路

配置文件 `~/.dsh/profiles/desktop/cordis.patch.yml`：

```yaml
- id: llm-pi-ai
  config:
    providers:
      opencode-go:
        models: [ deepseek-v4.1-flash ... ]
        apiKeyEnv: OPENCODE_GO_API_KEY     # 付费 key
- id: agent-default-model
  config: { provider: opencode-go, model: deepseek-v4.1-flash, reasoningEffort: high }
```

provider 来自 DSH 内置的 `@earendil-works/pi-ai`，目录里模型声明的 baseUrl 是：

```
https://opencode.ai/inference/go/v1      (chat 路由，openai-completions 协议)
```

出网走公司代理 `10.71.251.52:3128`（直连实测不通，见下）。`dsh-opencode-bridge`
在 `profiles/desktop/node_modules` 里已不存在。

## 2. 会话日志里的真实重试记录（决定性证据）

解压当前会话 `session.v4.jsonl.zstd` 后统计 `llm/retry` 事件：

| 指标 | 值 |
| --- | --- |
| 重试次数 | **77 ~ 86 次**（随会话继续增长） |
| 失败码 | **100% 是 `TRANSPORT`，消息 `Connection error.`** |
| 其它码（RATE_LIMIT/SERVER/TIMEOUT/EMPTY_RESPONSE） | **0 次** |
| 第几次重试成功 | #1: 57 次，#2: 17，#3: 2，#4: 1（绝大多数重试一次就好） |
| 失败尝试耗时 | min 735ms / p50 **914ms** / p95 2.6s / max 7.0s |
| 耗时分布 | <1s: 53，1~5s: 32，5~20s: 1，**20~60s: 0，>60s: 0** |

重试策略（事件里的 `policyKey`）：

```json
["normal", 5, ["EMPTY_RESPONSE","RATE_LIMIT","SERVER","TIMEOUT","TRANSPORT"], 500, 10000, 0.1]
```

即 normal 模式、最多 5 次、退避 500ms~10s、抖动 10%。界面上的
「已重试模型请求 (n/5) · 2s」就是这里的第 n 次尝试 + 退避等待。

**关键结论：没有一次是"超时"。** 失败全部在 1 秒上下返回 `Connection error.`，
典型的重试成功在 +0.5s~+4s。如果是网络慢/代理卡，单次失败会拖到几十秒。

## 3. 网络路径实测（2026-12-04 15:00 左右）

| 测试 | 结果 |
| --- | --- |
| 代理 → `opencode.ai/inference/go/v1/models` | **200，0.9s** |
| 代理 → 同一 URL × 12 并发 | 全部 **200，0.93~1.04s** |
| 代理 → GitHub Release 23MB | 5.4s（≈4.2 MB/s） |
| 直连 `opencode.ai` | **10s 超时，code=000**（必须走代理） |
| keep-alive 复用（空闲 10s / 30s 后同一连接再请求） | 200，0.24~0.25s，未复现失败 |

也就是说：带宽、建连、并发、keep-alive 复用在"短请求"上都正常，
但模型请求（POST + SSE 长连接）里有约 1 秒级的瞬时连接失败。

## 4. 结论：问题在"连接层"，不是带宽/超时/限流

- 失败码是 `TRANSPORT`（fetch 层的连接错误），不是 429、不是 5xx、不是 `TIMEOUT`；
- 失败瞬间返回（中位 0.9s），下一次重试立刻成功 → 典型的**连接被对端重置/拒绝**；
- 其余请求速度正常 → 不是代理"慢"。

最像的是 **CCProxy 对一部分 CONNECT 隧道/长连接的直接重置或拒绝**
（并发连接数上限、对特定目标的策略、或连接表压力）。上游 Cloudflare 侧偶发
RST 也不能完全排除，但同一台机器上短请求 12 并发全成功，更像代理侧。

## 5. 换代理能不能解决

| 方案 | 预期 |
| --- | --- |
| 换成**另一个代理实现/出口**（本地 clash 之类，别的代理服务器） | 很可能有效——连接重置是代理行为，换一个不复位连接的代理就没了 |
| 换成同一个 CCProxy 的另一个端口/同一台设备 | 无效，行为一样 |
| 不挂代理直连 | 无效，`opencode.ai` 直连 10s 超时 |
| 换成同样有并发/连接限制的企业代理 | 可能只是概率降低 |

**验证方法**：换代理后跑 10 分钟同样的操作，数「已重试模型请求」次数；
或者用手机热点（同样需要能访问 opencode.ai）对照，若重试消失即可确认是代理。
另外可以让 IT 查一下 CCProxy 的**并发连接数上限**和**对 opencode.ai 的访问策略**。

其它可减轻的做法：少并行（一次别开多个子 agent / 并行工具），
请求体越小越好；插件/DSH 侧没有"重试次数调大"的开关，5 次是 normal 模式上限。

## 6. 复现脚本（`_analysis_artifacts/`）

| 脚本 | 作用 |
| --- | --- |
| `session_retry_scan.mjs` | 解压会话日志、列出 `llm/retry` 事件 |
| `session_retry_stats.mjs` | 失败码分布、重试次数、失败耗时分布 |
| `session_retry_context.mjs` | 打印某次重试前后的事件原文（attempt 里带 finish 原因） |
| `proxy_keepalive_probe.mjs` | 同一 keep-alive 连接空闲 N 秒后再请求，复现连接复用失败 |
| `asar_extract.py` / `asar_strings.py` | 从 `app.asar` 取 provider/retry 源码（DSH 未解包） |

坑：`session.v4.jsonl.zstd` 是**多个独立 zstd 帧追加**写的，Node 的
`createZstdDecompress` 只解第一帧（只得到 1 行）；要按 `28 B5 2F FD` 魔数切帧后
逐帧 `zstdDecompressSync`。

## 7. 附：本机残留的一个明文 key

`~/.dsh/profiles/desktop/test_fetch2.js`（调试脚本）里写死了一个
`api.deepseek.com` 的 `sk-` key，建议删掉或改成读环境变量。
