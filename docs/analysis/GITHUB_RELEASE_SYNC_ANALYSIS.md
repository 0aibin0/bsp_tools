# GitHub Release 落后导致旧客户端看不到新版本 —— 分析 + 解决

日期：2026-12-04
关联版本：v3.2.46（tag `v3.2.46`，提交 `f2106b8`）
产物：`https://github.com/0aibin0/bsp_tools/releases/tag/v3.2.46`

## 1. 现象

旧版本客户端（v3.2.45 及以前，也就是还没有"Release 落后于 tag"修复的版本）
点侧边栏「检查更新」，永远提示 **"已是最新版本"**，看不到 v3.2.41 ~ v3.2.46
任何一个新版本。而 v3.2.46 自己（新代码）在同样的网络下能正确提示。

## 2. 根因

### 2.1 GitHub 侧的现状

- 仓库只有 **v3.2.40** 建过 Release（`releases/467337518`，带 `DisplayTools.exe` 附件）。
- v3.2.41 ~ v3.2.46 **只推了 tag，没有建 Release**。
- GitHub 的 `GET /repos/0aibin0/bsp_tools/releases/latest` 只认"最新的 Release"，
  不会跟进只有 tag 的版本 → 恒返回 **v3.2.40**。

### 2.2 旧客户端代码（v3.2.45，`update_check.UpdateChecker.run()`）

```text
1) GET /releases/latest
2) 只要有 release、tag 非空 → 直接采用这个 tag，不再看 tags API
3) is_newer("v3.2.40") vs 当前版本 → False → "已是最新版本"
```

即：**只要存在一个比现状旧的 Release，旧客户端就再也看不到更新**。
tags API 的兜底只在"完全没有 Release"（404）时才会走。

### 2.3 为什么 v3.2.46 的代码修复救不了旧客户端

v3.2.46 改成"Release 与 tags 取版本较大的那个，Release 没有附件时回退仓库
`bsp_tools/dist/DisplayTools.exe`"。但这段代码只存在于新版本里；旧客户端跑的是
旧代码，**代码修复对已经发出去的客户端无效**，只能改服务端状态（建 Release）。

## 3. 解决

在 GitHub 网页上建 **Release v3.2.46**：

| 项 | 值 |
| --- | --- |
| tag | `v3.2.46`（已存在，选已有 tag，不新建） |
| 标题 | `DisplayTools v3.2.46` |
| 标签 | Latest（默认勾选） |
| 附件 | `bsp_tools/dist/DisplayTools.exe`，**23,000,826 字节** |
| sha256 | `3cc51eef735b53be6899f205fb4aeec6b7018dc0c922dcc03901512d16caa411` |

做法：本机没有 `gh` CLI、也没有 GitHub token，用 agent 浏览器（已登录
`xuebin.yin`，该账号对 `0aibin0/bsp_tools` 有 admin）打开
`/releases/new?tag=v3.2.46` 填表上传后 Publish。上传前先实测过 exe 版本：
启动 `bsp_tools/dist/DisplayTools.exe`，窗口标题是 `DisplayTools v3.2.46`。

## 4. 验证结果（可复现）

脚本：`_analysis_artifacts/verify_update_release.py`
（依赖同目录 `legacy_update_check_v3245.py`，那是从 tag `v3.2.45` 里原样导出的
旧代码；只把 `theme.APP_VERSION` 改成 `v3.2.45` 代表旧客户端，其余逻辑原样跑）

```text
== 旧客户端（v3.2.45 代码）视角 ==
  release_tag : v3.2.46
  source      : release
  asset       : DisplayTools.exe
  asset_size  : 23000826
  is_newer    : True
  verdict     : 发现新版本 v3.2.46（当前 v3.2.45），可从Release 附件直接下载 DisplayTools.exe

== 用旧客户端代码真实下载附件 ==
  下载大小 : 23000826
  下载sha256: 3cc51eef735b53be6899f205fb4aeec6b7018dc0c922dcc03901512d16caa411
  与本地一致: True

== 当前客户端（v3.2.46 代码）视角 ==
  release_tag : v3.2.46
  is_newer    : False          # 已是最新，不会重复提示

结论: PASS — 老客户端能看到并下载到正确的新版本
```

API 侧（匿名，模拟旧客户端不带 token 的请求）：

- `GET /repos/0aibin0/bsp_tools/releases/latest` → `tag_name: v3.2.46`，
  `draft: false`，`prerelease: false`，
  附件 `DisplayTools.exe` `size: 23000826`，`digest: sha256:3cc51eef...411`，
  `browser_download_url`: `https://github.com/0aibin0/bsp_tools/releases/download/v3.2.46/DisplayTools.exe`

## 5. 后续建议

1. **每次发版都要建 Release**（tag 用新版本号、附件放 `DisplayTools.exe`）。
   只要 Release 一直跟着最新的 tag 走，所有客户端都能正常提示。
   现在已经落后一次的 v3.2.41 ~ v3.2.45 不必补建，v3.2.46 已是 latest，旧客户端
   会直接看到 v3.2.46 并升上来；升上来之后就自带 tags 兜底了。
2. v3.2.46+ 客户端即使 Release 落后也能靠 tags 兜底（不需要附件，直接从仓库
   `bsp_tools/dist` 取 exe），所以第二次落后不会再把新客户端卡死。
3. 可选自动化（**本次未做，未改仓库/CI**）：`.github/workflows/checks.yml` 增加
   一个 `tags: ['v*']` 触发的 job，用 `softprops/action-gh-release` 以
   `GITHUB_TOKEN`（`permissions: contents: write`）自动建 Release 并挂
   `bsp_tools/dist/DisplayTools.exe`。需要 commit + push 才能生效，等确认后再做。

## 6. 踩坑记录

- **本机 `ops_bash` 不可用**：报 `EXECUTOR_UNAVAILABLE ... Niubash version
  publication rename failed (EPERM)`，所有命令改走 `terminal` 持久会话执行。
- **terminal 里贴多行 PowerShell 会被逐行提交**：here-string（`@'...'@`）直接粘
  进去会散架，多行脚本必须先写成 `.py` 文件再 `python xxx.py`。
- **Release 表单的文件名不在文本节点里**：上传完那一行 `innerText` 只有
  `(21.94 MB)`，文件名在 `<input class="js-release-asset-filename">` 的 `value`
  里；判断上传完成看 `li.js-release-file` 的 `data-state="uploaded"`。
  文件输入框是 `#releases-upload`（`sr-only`，看不见但可用）。
- **exe 里搜不到版本号字符串**：PyInstaller 把 pyc 压进 PYZ，直接扫二进制
  `Contains("v3.2.46")` 返回 False，不能据此判断版本；验证版本要启动 exe 看
  窗口标题（`DisplayTools v3.2.46`）。
- **`Stop-Process -Force` 会留下解包目录** `bsp_tools/dist/_MEIxxxxxx`，要手动删
  （`.gitignore` 里有 `_MEI*`，不会污染 git，但会占空间）。
- 单实例：杀进程后要等 5~6 秒再启动，否则新进程会自己退出。

## 7. 只推 master、不推 tag 会怎样（2026-12-08 补充）

**结论：应用内「检查更新」不会看到新版本。**

依据 `bsp_tools/update_check.py`（v3.2.46+）：

- 版本只有两个来源：`GET /repos/0aibin0/bsp_tools/releases/latest` 的 `tag_name`，
  和 `GET /repos/0aibin0/bsp_tools/tags` 的 tag 列表；两者取较大的那个跟本地
  `APP_VERSION` 比较。
- `master` 分支上的提交（哪怕改了 `APP_VERSION`、提交了新 exe）**完全不参与**比较。

| 场景 | /releases/latest | /tags 最新 | 应用内表现 |
| --- | --- | --- | --- |
| 只推 master（版本号改了、没打 tag） | 旧 tag | 旧 tag | 「已是最新版本」，不更新 |
| 打了 tag 但没 `git push` tag | 旧 tag | 旧 tag | 同样看不到 |
| 推 tag 且 CI 建 Release 成功 | 新 tag | 新 tag | 发现新版本 → 下载 Release 附件 |
| 推 tag 但该提交没带新 exe | 新 tag | 新 tag | 提示有新版，下载到的是旧 exe |

正确姿势：bump → 打包 → commit（含 exe）→ `git tag vX.Y.Z` →
`git push origin master vX.Y.Z`。注意 `git push origin master` **不会**顺带推 tag，
要显式写 tag 或 `git push --tags`。

可选防线（未做）：CI 在 master 推送时比对「`APP_VERSION` 是否大于最新 tag」，
大于就发 warning，用来抓「改了版本号却忘记打 tag」。
