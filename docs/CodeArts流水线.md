# CodeArts 流水线：跑出一条能看的运行记录

> 2026-11-03。目的不是「有流水线」，是**有一屏能证明这东西真的构建得起来**的记录。
>
> ⚠️ **失败记录比没有记录更难看。** 所以先把下面「跑之前必须确认」那一条看完再点执行。

---

## 一、跑之前必须确认的一件事：执行机的 JDK 版本

> ✅ **2026-11-04 已确认：执行机有 JDK 21**（构建任务里的工具版本是 `maven3.9.5-jdk21`），
> 不用改代码，也不用降版本。
>
> 下面是当时写的排查思路，留着 —— 换执行机或换项目时还会用到。

这个项目**要 Java 21**，只因为一处代码：

```java
// server/src/main/java/com/jieling/service/SimulationService.java:45
private final ExecutorService executor = Executors.newVirtualThreadPerTaskExecutor();
```

`newVirtualThreadPerTaskExecutor()` 是 Java 21 才有的虚拟线程 API。
用 JDK 17 编会直接报「找不到符号」。

**先去构建任务的「环境配置 → JDK版本」看有没有 21。**

| 情况 | 怎么做 |
|---|---|
| 有 **JDK 21** | 选 21，按下面第三节走 |
| 只有 17 或更低 | **先别建流水线**，告诉我一声。我把那一行换成 `newCachedThreadPool()`、`<java.version>` 降到 17 —— 只动这两个地方，全局就这一处用了 21。改完本地跑一遍测试再推，然后你再建 |

> 顺带说明：改成平台线程池对现在这个量级（一次一个预演任务）没影响，
> 但如果以后要同时跑几十场，虚拟线程的优势就没了。所以**只在执行机真没有 21 时才改**。

---

## 二、这条流水线要做什么

```
代码源（CodeArts Repo, main 分支）
  ├─ 阶段 1：前端构建   npm ci && npm run build   → web/dist
  └─ 阶段 2：后端构建   mvn package（连测试）       → server/target/*.jar
      ↓
   归档制品：jieling-server-0.1.0.jar + web/dist
```

**两个产物都要归档。** 因为前端是**运行时**从磁盘读的，不是打进 jar 里的 ——
`server/src/main/java/com/jieling/config/DistLocator.java` 找的是
「jar 所在目录的同级 `web/dist`」。只归档 jar，拿出去跑起来是白屏。

> **2026-11-18 起去掉 `-DskipTests`。** 后端起先 `server/src/test/` 是空的，
> 跳不跳都一样；现在有 7 条（`CaseApiTest` 接口主线、`PlanVersionTest` 版本号与连带删除），
> 本地 `mvn -B test` 全绿，跑一遍约 15 秒。**流水线是唯一能证明「这东西构建得起来」的
> 那一屏**，测试挂在上面才有意义。

---

## 三、控制台操作（约 5 分钟）

### 1. 新建流水线

CodeArts → **流水线** → 新建流水线 → 选 **「空模板」**

> 别选「Maven构建」模板 —— 它会只给你一个 Maven 阶段，
> 而且默认 JDK 不一定对，改起来比从空模板搭还麻烦。

### 2. 配代码源

第一个节点选 **代码源**：
- 仓库：`jieling-shapan`（就是刚才推上去那个）
- 分支：`main`

### 3. 加两个构建阶段

每个阶段选 **「Shell」** 类型的步骤（比选专门的 Maven/npm 任务灵活，版本自己控）。

**阶段 1 · 前端**
```bash
cd web
npm ci --registry=https://registry.npmmirror.com
npm run build
```

**阶段 2 · 后端**
```bash
mvn -B -f server/pom.xml clean package \
  -Dmaven.repo.local=$HOME/.m2/repository
```

> `-B` 是批处理模式，日志干净、不会卡在交互提示上。
> 第一次跑要下依赖（约 100 MB），**3～8 分钟**，第二次起走缓存快很多。

### 4. 归档制品

阶段 2 后面加一个 **「上传制品」/「归档」** 步骤：
- 路径 1：`server/target/*.jar`
- 路径 2：`web/dist/**`

### 5. 执行计划

设成 **手动触发**（够用了，自动触发容易在推送时刷出一堆失败记录）。

### 6. 点「执行」

跑完在 **执行历史** 里能看到这一条记录 —— **那就是留证要截的屏**。

---

## 四、常见失败与处理

| 报错 | 原因 | 怎么办 |
|---|---|---|
| `invalid target release: 21` / `找不到符号 newVirtualThreadPerTaskExecutor` | 执行机 JDK 不是 21 | 见第一节，告诉我改代码 |
| Maven 依赖下载卡住/超时 | 没走国内镜像 | 构建步骤里加 `-Dmaven.wagon.http.ssl.insecure=true`，或在「私有依赖库」里配 `https://repo.huaweicloud.com/repository/maven/` |
| `npm ci` 报 lock 文件不匹配 | package-lock 是旧版本生成的 | 告诉我，我本地 `npm install` 重新生成一份推上去 |
| `vite: command not found` | 忘了 `npm ci` | 检查阶段 1 是不是两条命令都在 |
| 归档失败、找不到 jar | `mvn` 没加 `-f server/pom.xml`（在仓库根跑会用根 pom，不存在） | 补上 `-f` |

---

## 五、实际跑出来的记录（2026-11-04）

![流水线成功](截图-CodeArts-流水线成功.png)

`#2` 运行成功，**1 分 22 秒**，两个阶段都绿：
流水线源 → 构建和检查（构建 1m22s、代码检查 51s）。

### 中途失败过一次，记在这里

第一次构建报的是：

```
[ERROR] The goal you specified requires a project to execute but
        there is no POM in this directory (***/).
```

原因就是第四节第 5 条写的那个坑：**构建任务的 Maven 步骤默认在仓库根目录跑**，
而我们的 pom 在 `server/pom.xml`。补上 `-f server/pom.xml` 之后通过。

> 失败日志本身没放进仓库。要复现这个坑，上面这三行报错已经够了 ——
> 留一张红色的失败截图在 docs 里，帮不了任何人。

⚠️ **验收时要看的是构建日志里的 `BUILD SUCCESS`**，不是流程图上那个绿勾 ——
绿勾只说明「这个步骤没报错退出」，如果步骤配成空命令，它也会是绿的。

---

## 六、跑通之后截三张

1. **流水线运行详情页** —— 能看到「成功」、耗时、各个阶段都打了勾
2. **构建日志的一屏** —— 能看到 `BUILD SUCCESS` 和 `built in Xs`（前端）
3. **制品列表** —— 能看到 jar 和 web/dist

存成 `docs/截图-CodeArts-流水线.png` 之类，告诉我，我在
[docs/开源说明.md](开源说明.md) 里补一节引用。

---

## 七、如果实在跑不通

流水线的价值是**证明它能构建**，不是流水线本身。
如果卡在环境问题上超过半小时，可以退一步：

**本地构建 + 记录命令和输出**，照样能当证据：

```bash
cd web && npm ci && npm run build          # 记录输出
mvn -B -f server/pom.xml clean package     # 记录 BUILD SUCCESS
```

把这两段输出存进 `experiments/runs/build_YYYYMMDD.txt`，一起提交。
诚实标注「流水线因执行机 JDK 版本未跑通，构建在本地完成」——
**比放一条失败的流水线记录强。**
