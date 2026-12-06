# -*- coding: utf-8 -*-
"""
启动 Java 服务，凭据从项目根的 .env 读。

为什么要有这个脚本：
    数据库密码不该出现在命令行历史里（`ps` 就能看到），
    也不该贴进聊天。统一走 .env，这里只做「读出来塞进环境变量」。

用法：
    D:/python/python.exe scripts/run_java.py            # 用 mysql profile
    D:/python/python.exe scripts/run_java.py dev        # 文件版 H2，落在 server/data/
    D:/python/python.exe scripts/run_java.py postgres   # 云端 RDS PostgreSQL（.env 填连接串）

⚠️ dev 用的是**文件**库，不是内存库（2026-11-18 改）。重启数据还在，
   要清空就停服务删掉 `server/data/`。
"""

import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
ENV_FILE = ROOT / ".env"

# 这些键会从 .env 带进 Java 进程。键名和 application.yml 里的占位符一致。
PASS_THROUGH = (
    "JIELING_DB_URL",
    "JIELING_DB_USER",
    "JIELING_DB_PASSWORD",
    "JIELING_PY_BASE_URL",
    "JIELING_PY_TIMEOUT",
    # 界面右上角显示「模型：xxx」用，必须和 Python 实际用的一致
    "JIELING_MODEL_PARTY",
)


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    if not ENV_FILE.exists():
        return env
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def main() -> int:
    profile = sys.argv[1] if len(sys.argv) > 1 else "mysql"

    env = dict(os.environ)
    loaded = load_env()
    missing = []
    for key in PASS_THROUGH:
        value = loaded.get(key)
        if value:
            env[key] = value
        elif key.startswith("JIELING_DB_"):
            missing.append(key)
    env["JIELING_PROFILE"] = profile

    if profile in ("mysql", "postgres") and missing:
        print("❌ .env 里缺这些，先填上再启动：", ", ".join(missing))
        print("   建库和用户见 docs/MySQL本地配置.md / docs/部署指南.md")
        return 1

    print(f"启动 Java，profile={profile}")
    if profile in ("mysql", "postgres"):
        # 只打印主机和库名，不打印用户名密码
        url = env.get("JIELING_DB_URL", "")
        safe = url.split("?")[0]
        print(f"  数据库：{safe}")

    # ⚠️ Windows 上 mvn 是 mvn.cmd，直接传 "mvn" 会 FileNotFoundError
    mvn = shutil.which("mvn") or shutil.which("mvn.cmd") or shutil.which("mvn.bat")
    if not mvn:
        print("❌ 找不到 mvn。确认 Maven 在 PATH 里，或手动：")
        print("   cd server && mvn -q -B spring-boot:run")
        return 1

    cmd = [mvn, "-q", "-B", "spring-boot:run"]
    return subprocess.call(cmd, cwd=SERVER, env=env)


if __name__ == "__main__":
    sys.exit(main())
