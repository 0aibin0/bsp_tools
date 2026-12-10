"""只保留最近 N 个 GitHub Release（默认 3），更早的连附件一起删掉。

只在 CI 里跑（release.yml 发版后自动调用，prune_releases.yml 可手动触发）。
本地没有 token，所以不做本地入口。

环境变量：
    GITHUB_TOKEN   仓库可写 token（workflow 里用 secrets.GITHUB_TOKEN）
    GITHUB_API     https://api.github.com/repos/<owner>/<repo>
    KEEP_RELEASES  保留几个，默认 3

行为：
    - GET /releases 默认按创建时间倒序，保留前 KEEP 个；
    - 其余逐个 DELETE（附件随 Release 一起删，不可恢复）；
    - tag 不删：tag 只是历史指针，重新推 tag 才会再建 Release。
"""

import json
import os
import sys
import urllib.error
import urllib.request

KEEP = int(os.environ.get("KEEP_RELEASES", "3"))
API = os.environ["GITHUB_API"].rstrip("/")
TOKEN = os.environ["GITHUB_TOKEN"]


def call(method, url):
    request = urllib.request.Request(url, method=method, headers={
        "Authorization": "Bearer " + TOKEN,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
    return json.loads(body) if body else []


def main():
    releases = call("GET", API + "/releases?per_page=100")
    if len(releases) <= KEEP:
        print("当前 %d 个 Release，不超过 %d 个，不用清理" % (len(releases), KEEP))
        return 0
    print("当前 %d 个 Release，保留最近 %d 个，删除 %d 个"
          % (len(releases), KEEP, len(releases) - KEEP))
    for release in releases[KEEP:]:
        try:
            call("DELETE", API + "/releases/" + str(release["id"]))
        except urllib.error.HTTPError as exc:
            print("删除 %s 失败：%s %s" % (release["tag_name"], exc.code, exc.reason))
            return 1
        print("已删除 %s（附件 %d 个）"
              % (release["tag_name"], len(release.get("assets", []))))
    print("保留：", ", ".join(item["tag_name"] for item in releases[:KEEP]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
