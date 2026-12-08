# -*- coding: utf-8 -*-
"""端到端验证：GitHub Release v3.2.46 能不能被「老客户端」看到并下载。

模拟对象是 v3.2.45 的 `update_check.py`（同目录 `legacy_update_check_v3245.py`
是从 tag v3.2.45 里原样导出的文件），只把 `theme.APP_VERSION` 换成
"v3.2.45" 代表旧客户端，其余代码（/releases/latest 取 tag、pick_asset 挑附件、
repo_asset 兜底）全部走真实逻辑，并且真的把附件下载下来比对 sha256。

用法（仓库根目录）：

    .venv\\Scripts\\python.exe _analysis_artifacts\\verify_update_release.py
"""

import hashlib
import importlib.util
import os
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
LOCAL_EXE = os.path.join(REPO, "bsp_tools", "dist", "DisplayTools.exe")

sys.path.insert(0, os.path.join(REPO, "bsp_tools"))


class _StubConfig(dict):
    """替掉 app_config.config()：只读验证，不碰本机 DisplayTools.json。"""

    def get(self, key, default=None):
        return default


class _StubAppConfig(object):
    @staticmethod
    def config():
        return _StubConfig()

    @staticmethod
    def data_dir():
        return tempfile.gettempdir()


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def legacy_client_view():
    """按 v3.2.45 的代码路径，看旧客户端会显示什么。"""
    legacy = load_module("legacy_uc_v3245",
                         os.path.join(HERE, "legacy_update_check_v3245.py"))
    legacy.app_config = _StubAppConfig()
    legacy.theme.APP_VERSION = "v3.2.45"          # 假装自己是旧客户端

    result = {"client": "v3.2.45", "ok": False}
    release = legacy.fetch_latest_release()        # 请求 /releases/latest
    tag = (release or {}).get("tag") or ""
    result["release_tag"] = tag
    if not tag:
        result["verdict"] = "看不到更新（/releases/latest 没有可用 Release）"
        return result, legacy, None

    asset = legacy.pick_asset(release.get("assets") or [])
    source = "release"
    if asset is None:
        asset = legacy.repo_asset(tag)
        source = "repo"
    result["source"] = source if asset else ""
    result["asset"] = (asset or {}).get("name") or ""
    result["asset_size"] = int((asset or {}).get("size") or 0)
    result["is_newer"] = legacy.is_newer(tag)
    if result["is_newer"]:
        where = "仓库" if source == "repo" else "Release 附件"
        result["verdict"] = "发现新版本 {}（当前 {}），可从{}直接下载 {}".format(
            tag, "v3.2.45", where, result["asset"] or "安装包")
        result["ok"] = True
    else:
        result["verdict"] = "已是最新版本（v3.2.45）"
    return result, legacy, asset


def current_client_view():
    """当前 v3.2.46 的代码：应判定「已是最新版本」。"""
    current = load_module("current_update_check",
                          os.path.join(REPO, "bsp_tools", "update_check.py"))
    current.app_config = _StubAppConfig()
    # theme 是同一个模块对象，上面为了模拟旧客户端改成了 v3.2.45，这里改回来
    current.theme.APP_VERSION = "v3.2.46"
    release = current.fetch_latest_release()
    release_tag = (release or {}).get("tag") or ""
    newest_tag, _ = current.latest_tag()
    tag = release_tag
    if newest_tag:
        if (current.parse_version(newest_tag) or (0, 0, 0)) > \
           (current.parse_version(release_tag) or (0, 0, 0)):
            tag = newest_tag
    return {
        "client": current.theme.APP_VERSION,
        "release_tag": release_tag,
        "newest_tag": newest_tag,
        "decided_tag": tag,
        "is_newer": current.is_newer(tag),
    }


def main():
    report = {}
    print("== 本地 exe ==")
    print("  path  :", LOCAL_EXE)
    print("  size  :", os.path.getsize(LOCAL_EXE))
    print("  sha256:", sha256(LOCAL_EXE))
    report["local_size"] = os.path.getsize(LOCAL_EXE)
    report["local_sha256"] = sha256(LOCAL_EXE)

    print("\n== 旧客户端（v3.2.45 代码）视角 ==")
    legacy_result, legacy_mod, asset = legacy_client_view()
    for key, value in legacy_result.items():
        print("  {:<12}: {}".format(key, value))
    report["legacy"] = legacy_result

    if asset:
        print("\n== 用旧客户端代码真实下载附件 ==")
        target = os.path.join(tempfile.gettempdir(), "DisplayTools_downloaded.exe")
        if os.path.isfile(target):
            os.remove(target)
        try:
            legacy_mod.download_asset(asset, target)
            size = os.path.getsize(target)
            digest = sha256(target)
            print("  下载大小 :", size)
            print("  下载sha256:", digest)
            print("  与本地一致:", size == report["local_size"]
                  and digest == report["local_sha256"])
            report["download"] = {
                "size": size,
                "sha256": digest,
                "matches_local": size == report["local_size"]
                                 and digest == report["local_sha256"],
            }
            os.remove(target)
        except Exception as exc:                   # noqa: BLE001
            print("  下载失败:", type(exc).__name__, exc)
            traceback.print_exc()
            report["download"] = {"error": "{0}: {1}".format(type(exc).__name__, exc)}

    print("\n== 当前客户端（v3.2.46 代码）视角 ==")
    try:
        current_result = current_client_view()
        for key, value in current_result.items():
            print("  {:<12}: {}".format(key, value))
        report["current"] = current_result
    except Exception as exc:                       # noqa: BLE001
        print("  失败:", type(exc).__name__, exc)
        report["current"] = {"error": str(exc)}

    ok = (report.get("legacy", {}).get("ok")
          and report.get("download", {}).get("matches_local"))
    print("\n结论:", "PASS — 老客户端能看到并下载到正确的新版本" if ok
          else "FAIL — 见上面的输出")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
