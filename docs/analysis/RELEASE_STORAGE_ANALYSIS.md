# GitHub 存储口径实测：Release 附件 vs 仓库大小

日期：2026-12-10（v3.2.54 发布后）
问题：以前的 Release 会不会算进 GitHub 仓库大小？免费额度是不是 5 GB？

## 1. 实测数据（api.github.com）

| 项 | 数值 | 怎么来的 |
| --- | --- | --- |
| 仓库 git 体积 | **66,173 KB ≈ 64.6 MB** | `GET /repos/0aibin0/bsp_tools` 的 `size` 字段（含全部历史） |
| Release 附件合计 | **219.74 MB**（10 个 Release / 10 个附件） | `GET /releases?per_page=100` 逐个 asset 求和 |
| 历史里的 exe 原件 | 42 个 blob，原始合计 **1,183 MB** | `git rev-list --objects --all` + `git cat-file -s` |
| 本机 `.git` 压缩后 | **59.61 MiB**（gc 后） | `git count-objects -vH` |

结论：**Release 附件不计入仓库大小**。仓库的 64.6 MB 全部来自 git 历史，
之所以 42 个 exe 原件 1.16 GB 只占 64.6 MB，是 git 对「相似的相邻二进制」做了 delta 压缩，
每个新版本基本只多几 MB。

## 2. 5 GB 这个数字的来源

GitHub 没有对「Release 附件总量」设配额或计费，相关限制是另外几条：

| 限制 | 具体值 | 适用对象 |
| --- | --- | --- |
| 单个 Release 附件 | ≤ 2 GB | Releases |
| 单个文件（git） | 警告 50 MB / 拒绝 100 MB | 仓库文件 |
| 仓库体积建议 | 建议 < 1 GB；超过 5 GB 可能收到 GitHub Support 邮件 | 仓库 |
| GitHub Packages 存储 | 免费 500 MB | Packages |
| Actions 存储 | 免费 500 MB | Actions artifacts |
| Git LFS | 免费 1 GB 存储 + 1 GB/月流量 | LFS |

「5 GB」最可能是**仓库体积的建议值**（超过会有人联系你），不是 Release 配额；
免费账号真正卡额度的是 Packages / Actions 的 500 MB。

## 3. 增长估算

- Release 附件：每版 +20 MB（附件不去重、不压缩）→ 每周一版的话，累计到 5 GB 约 **4.8 年**；
- 仓库 git：每版 +2~3 MB（delta 后）→ 每周一版一年也就 +150 MB 左右。

## 4. 可选的三种做法

| 方案 | 动作 | 效果 |
| --- | --- | --- |
| A. 保持现状 | 发版继续把 exe 提交进 `bsp_tools/dist/` | 仓库缓慢增长，但 64.6 MB 离 1 GB/5 GB 很远 |
| B. 只放 Release（推荐） | 发版不再 `git add` exe，CI 已经把 exe 传到 Release 附件 | 仓库体积从此基本不涨；代价是 clone 后要跑一次构建才有 exe |
| C. 清理历史 | `git filter-repo` 剥掉历史里的 exe + force push | 仓库 64.6 MB → 约 2 MB；但会改写所有 tag，已发布版本的 commit 会变 |

旧 Release 附件可以删（省 219.74 MB 的 Release 存储），但**不会**减小仓库体积——两者是分开的。

## 4.1 已落地：Release 固定只留 3 个（2026-12-10）

用户口径：**Release 列表固定 3 个**。实现分两层：

| 层 | 文件 | 作用 |
| --- | --- | --- |
| 一次性清理 | Actions → `prune releases` → Run workflow | 首次运行把存量 10 个收敛到 3 个（已执行，run 48511668516 success） |
| 长期自动 | `devtools/prune_releases.py` + `.github/workflows/release.yml` 末尾一步 | 每次发版上传 exe 后自动删掉第 4 个及更早的 Release（连附件一起） |
| 手动兜底 | `.github/workflows/prune_releases.yml` | 任何时候可以在 Actions 页面点 Run workflow 再清一次 |

清理后实测：

| 项 | 数值 |
| --- | --- |
| Release 数量 | **3**（v3.2.54 / v3.2.53 / v3.2.52） |
| 附件合计 | **64.04 MB**（原 219.74 MB） |
| 仓库 git 体积 | 64.62 MB（不受影响，两套存储） |

**tag 不删**：tag 只是历史指针、不占额外空间；重新推同一个 tag 才会重建 Release。
`devtools/prune_releases.py` 的保留数由 `KEEP_RELEASES` 控制（默认 3）。


## 5. 顺带做的清理

本机 `.git` 里还积着 1.20 GiB 松散对象（每次发版打包留下的），
`git gc --prune=now` 之后压成 **59.61 MiB**，本地磁盘省约 1.1 GB，不影响任何历史。

## 6. 复现

```powershell
$env:HTTPS_PROXY='http://10.71.252.38:3128'
.venv\Scripts\python.exe _analysis_artifacts\code_slim\release_size.py
```
