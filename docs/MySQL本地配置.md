# 本地 MySQL 配置

> 需要你做的只有两步，约 2 分钟。**密码不要贴进聊天**，只填进 `.env`。

---

## 第一步：建库 + 建专用用户

用 **root** 登录 MySQL（密码只有你知道）：

```bash
"D:\MySQL\MySQL Server 8.0\bin\mysql.exe" -u root -p
```

进去之后执行（**把下面那串密码换成你自己定的**）：

```sql
CREATE DATABASE IF NOT EXISTS jieling
  DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS 'jieling'@'localhost' IDENTIFIED BY '在这里填你定的密码';
GRANT ALL PRIVILEGES ON jieling.* TO 'jieling'@'localhost';
FLUSH PRIVILEGES;

-- 验证一下
SHOW DATABASES LIKE 'jieling';
```

> 为什么要专用用户：
> 1. 不用给 root 密码，出事影响面小；
> 2. 上华为云 RDS 时是同一套流程，只是换个地址。

---

## 第二步：把凭据填进 `.env`

打开项目根的 `.env`，把这三行填上：

```ini
JIELING_DB_URL=jdbc:mysql://127.0.0.1:3306/jieling?useUnicode=true&characterEncoding=utf8&serverTimezone=Asia/Shanghai&allowPublicKeyRetrieval=true&useSSL=false
JIELING_DB_USER=jieling
JIELING_DB_PASSWORD=你刚才定的密码
```

> ⚠️ 末尾那两个参数不能省：
> - `allowPublicKeyRetrieval=true` —— MySQL 8 默认用 `caching_sha2_password`，
>   不加这个，明文连接会报 `Public Key Retrieval is not allowed`
> - `useSSL=false` —— 本地不开 TLS

---

## 第三步：告诉我填好了

我会跑：

```bash
D:/python/python.exe scripts/run_java.py mysql
```

它会从 `.env` 读凭据塞进环境变量，**不经过命令行历史**。

---

## 我要验什么

| # | 验什么 | 怎么验 |
|---|---|---|
| 1 | 能连上 | 启动不报连库错误 |
| 2 | 表建对了 | 三张表 `jl_case` / `jl_plan` / `jl_run` 存在 |
| 3 | 端到端跑得通 | 建案子 → 存版本 → 预演 → 查历史，11 项 |
| 4 | **重启数据还在** | 这是和 H2 最大的区别，必须验 |
| 5 | 中文不乱码 | 建一个带中文的案子，查回来一模一样 |

---

## 出问题的话

| 报错 | 多半是 |
|---|---|
| `Access denied for user 'jieling'` | 密码不对，或用户没建在 `localhost` 上 |
| `Public Key Retrieval is not allowed` | URL 少了 `allowPublicKeyRetrieval=true` |
| `Unknown database 'jieling'` | 建库那条 SQL 没执行 |
| 中文变问号 | 库的字符集不是 `utf8mb4` |

---

## 以后上华为云 RDS

**只需要改 `.env` 里的 `JIELING_DB_URL`**，代码一行不用动：

```ini
JIELING_DB_URL=jdbc:mysql://<RDS 内网地址>:3306/jieling?useUnicode=true&characterEncoding=utf8&serverTimezone=Asia/Shanghai&allowPublicKeyRetrieval=true&useSSL=false
```

> 注意：RDS 通常**不开公网**，本地连不上。到时候要把 Java 服务也部署到同一个 VPC 里。
