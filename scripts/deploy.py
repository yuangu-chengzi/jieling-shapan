# -*- coding: utf-8 -*-
"""
一键重新部署到 ECS。

做四件事：打包 → 上传 → 解包 → 重启服务。

用法：
    D:/python/python.exe scripts/deploy.py           # 全量（含前端和 jar）
    D:/python/python.exe scripts/deploy.py ai        # 只传 Python 代码（改 prompt 时最快）
    D:/python/python.exe scripts/deploy.py web       # 只传前端（要先在 web/ 里 npm run build）
    D:/python/python.exe scripts/deploy.py jar       # 只传 Java（要先在 server/ 里 mvn package）
"""

from __future__ import annotations

import pathlib
import subprocess
import sys
import tarfile
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
KEY = r"C:/Users/20361/.ssh/jieling-key-20261206"
HOST = "root@1.95.219.7"
REMOTE = "/opt/jieling"


def ssh(cmd: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["ssh", "-i", KEY, "-o", "StrictHostKeyChecking=no", HOST, cmd],
        capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


def build_tar(parts: list[str], dest: pathlib.Path) -> None:
    with tarfile.open(dest, "w:gz") as tar:
        for part in parts:
            src = ROOT / part
            if not src.exists():
                raise SystemExit(f"❌ 找不到 {src}")
            if src.is_dir():
                for p in src.rglob("*"):
                    if p.is_file() and "__pycache__" not in p.parts:
                        tar.add(p, arcname=str(p.relative_to(ROOT)))
            else:
                tar.add(src, arcname=str(src.relative_to(ROOT)))


def main() -> int:
    which = sys.argv[1] if len(sys.argv) > 1 else "all"

    parts = {
        "ai": ["ai/app", "ai/server.py", "ai/worker.py", "ai/requirements.txt",
               "ai/cases"],
        "web": ["web/dist"],
        "jar": ["server/target/jieling-server-0.1.0.jar"],
        "corpus": ["corpus/statutes", "corpus/parsed/judgments.jsonl"],
    }[which] if which in ("ai", "web", "jar", "corpus") else (
        ["ai/app", "ai/server.py", "ai/worker.py", "ai/requirements.txt",
         "ai/cases", "web/dist", "server/target/jieling-server-0.1.0.jar",
         "corpus/statutes", "corpus/parsed/judgments.jsonl"]
    )

    # jar 在部署时改名到 server/ 下，保持一致
    if "server/target/jieling-server-0.1.0.jar" in parts:
        src = ROOT / "server/target/jieling-server-0.1.0.jar"
        if not src.exists():
            raise SystemExit("❌ jar 不存在，先在 server/ 里 mvn package")

    with tempfile.TemporaryDirectory() as td:
        tar = pathlib.Path(td) / "deploy.tar.gz"
        build_tar(parts, tar)
        size = tar.stat().st_size / 1024 / 1024
        print(f"打包 {which}：{size:.1f} MB")

        r = subprocess.run(
            ["scp", "-i", KEY, "-o", "StrictHostKeyChecking=no",
             str(tar), f"{HOST}:/tmp/deploy.tar.gz"],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            print("❌ 上传失败：", r.stderr[:300])
            return 1

    # 解包：jar 落在 server/ 下，其余按原相对路径
    extract = (
        f"cd {REMOTE} && tar -xzf /tmp/deploy.tar.gz && rm -f /tmp/deploy.tar.gz && "
        "if [ -f server/target/jieling-server-0.1.0.jar ]; then "
        "  mv server/target/jieling-server-0.1.0.jar server/ && rmdir server/target 2>/dev/null; fi && "
        "echo extracted"
    )
    r = ssh(extract)
    if "extracted" not in r.stdout:
        print("❌ 解包失败：", (r.stdout + r.stderr)[:300])
        return 1

    r = ssh("systemctl restart jieling-py jieling-worker jieling-java && sleep 3 "
            "&& systemctl is-active jieling-py jieling-worker jieling-java")
    print("服务状态：", r.stdout.strip().replace("\n", " / "))
    if "inactive" in r.stdout or "failed" in r.stdout:
        print("⚠️ 有服务没起来，去看日志：")
        print("   ssh -i", KEY, HOST, "journalctl -u jieling-java -n 50 --no-pager")
        return 1
    print("✅ 部署完成 → http://1.95.219.7:8101")
    return 0


if __name__ == "__main__":
    sys.exit(main())
