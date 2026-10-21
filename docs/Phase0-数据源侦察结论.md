# Phase 0 · 数据源侦察结论（工作流产出原文）

# Phase 0 数据源决策

## 结论先行

- **能拿到 10 份，路径是上海法院网（hshfy.sh.cn）**：已经有 3 份一审判决书全文保存到本地，补上翻页就能拿到 10 份以上，全程免登录、无验证码、无 WAF、零费用。
- **不要碰裁判文书网本体**：匿名状态下产出为 0，而且真正的障碍是登录、实名和当事人匹配，WAF 并不是主要障碍。
- **备源是 MNBVC-judgment**：现有 10 份相邻类判决书，其中严格按“相邻关系纠纷”案由的只有 5 份；可以继续抽分片扩充，但不能单源保证 10 份。
- **调解案例不是判决书**：可用于 Phase 0 第 2、3 项（写方案、角色扮演），不能用于第 1 项和判决五段回测。
- 跨源统计，本地已有 10 份严格案由全文（9 份一审 + 1 份二审）；按“全部一审”的最保守标准还差 1 份，上海翻页即可补齐。

---

## 1. 现在能拿 10 份的路径：上海法院网

### 实测证据

- 检索条件“案由=相邻关系纠纷、文书类别=判决书”，返回 **1,890 条，126 页 × 15 条**；详情页公开，无需登录即可访问。
- 已经保存到本地 3 份一审判决书全文：
  - `D:\agent-project\jieling-shapan\corpus\raw\probe\court-sites\shanghai-court\（2025）沪0116民初12005号_俞某与廖某相邻关系纠纷一审民事判决书.txt`（1,455 字）
  - `...\（2025）沪0101民初6309号_范某等与程某等相邻关系纠纷一审民事判决书.txt`（1,597 字）
  - `...\（2025）沪0115民初24710号_郭某与戴某等相邻关系纠纷一审民事判决书.txt`（6,959 字）
  - 这三份都能解析出“诉称”（实际写作“向本院提出诉讼请求”）、“辩称”、“经审理查明”（或“本院经审理认定事实如下”）、“本院认为”、“判决如下”，3/3 通过。
- 但现有脚本只取第 1 页；**第 1 页 15 条里只有 3 条一审**（已用本地存档复核）。所以直接重跑，仍然只有 3 份，必须翻页。

### 复现步骤（最小改动，约几分钟）

1. 修改 `D:\agent-project\jieling-shapan\scripts\probe\sh_court_fetch.py`：

```python
DELAY = 4          # 原 1.5，稳妥限速
MAX_DOCS = 10      # 原 3
```

2. 把 `main()` 里的单页检索替换为翻页循环：

```python
rows, total = [], None
for page in range(1, 9):                  # 1,890 条池子；不够再把 9 调大
    h = search(opener, page=page)
    rs, t = parse_rows(h)
    rows.extend(rs)
    total = total or t
    picked_n = len([r for r in rows
                    if "民初" in r["case_no"] or "一审" in r["title"]])
    if picked_n >= 15:                    # 10 必需 + 缓冲，抵消详情 404
        break
    time.sleep(DELAY)

seen = set()
rows = [r for r in rows if not (r["case_no"] in seen or seen.add(r["case_no"]))]
```

3. 运行：

```bash
D:/python/python.exe -I D:/agent-project/jieling-shapan/scripts/probe/sh_court_fetch.py
```

4. 验收：

```bash
D:/python/python.exe -I -c "import json; m=json.load(open(r'D:/agent-project/jieling-shapan/corpus/raw/probe/court-sites/shanghai-court/manifest.json',encoding='utf-8')); print(m['total_reported'], len(m['docs'])); [print(d['case_no'], d['text_chars'], d['sections']) for d in m['docs']]"
```

输出应有至少 10 份，每份 `sections` 含五段。脚本会自动跳过详情 404，所以上面留了 15 份缓冲。

### 手工复现的请求形态（脚本不可用时）

- 列表：`POST https://www.hshfy.sh.cn/shfy/gweb2017/flws_list_content_c.jsp`
  - `Content-Type: application/x-www-form-urlencoded`
  - `Referer: https://www.hshfy.sh.cn/shfy/gweb2017/flws_list_new.jsp?ajlb=aYWpsYj3D8crCz`
  - `X-Requested-With: XMLHttpRequest`
  - body 里 `ay/ajlb/wslb` 要二次 URL 编码（站点 JS 做了 `encodeURI(encodeURI(x))`），`pagesnum=N` 翻页。
- 详情：列表行 `onclick="showone('pa')"`；`GET https://www.hshfy.sh.cn/shfy/gweb2017/flws_view.jsp?pa=<urlencode(pa)>`，跟随 302，正文在 `<div id="wsTable">`。
- 原始页面按 GB18030 存盘，再抽 UTF-8 纯文本；建议 3–5 秒/请求。

### 即使不再抓，也能凑出 10 份的现状

跨源已保存到本地 10 份严格案由全文：

- 上海 3 份一审：沪0116民初12005、沪0101民初6309、沪0115民初24710；
- 上海 1 份二审：`D:\agent-project\jieling-shapan\corpus\raw\probe\wenshu\hshfy_2025_沪02民终10404号_王某与苏某戴某相邻关系纠纷二审民事判决书.txt`（3,760 字，段首是“上诉请求”而非“诉称”，解析器要加变体，或不计入主集）；
- 资阳 1 份一审：`D:\agent-project\jieling-shapan\corpus\raw\probe\wenshu\zyyj_2014_雁江民初2170号_王文林与陈艳都玉英相邻关系纠纷一审民事判决书.txt`（1,492 字）；
- MNBVC 5 份严格案由：京0113民初25840、豫1725民初1399、陕0826民初956、湘1003民初2131、晋0426民初416，均在 `D:\agent-project\jieling-shapan\corpus\raw\probe\datasets\neighbor_cases_10\`。

即 **9 份一审 + 1 份二审**。按“全部一审”的最保守标准还差 1 份，上海翻页可补齐；建议顺手补到 12 份留缓冲。

---

## 2. 四条路径逐条对比

| 路径 | 现在能产出 | 余量 / 可扩展 | 稳定性 | WAF / 登录 / 付费 | 代价 |
|---|---|---|---|---|---|
| **court-sites：上海法院网** | 3 份一审已保存到本地；翻页可 10+ | 1,890 条、126 页，详情公开 | 高；偶发详情 404；需 3–5s 限速 | 无 WAF、免登录、免费 | 十几次请求，几分钟 |
| **wenshu：裁判文书网本体** | 0（匿名） | 不适用 | 不可用 | 有 WZWS，但主要障碍是登录 + 实名 + 当事人匹配；不逆向 | 需账号，下载 code 2/3；不建议 |
| **wenshu 替代：资阳雁江法院** | 1 份 | 全站 396 份，单院 | 中低 | 无 / 免 / 免费 | 凑 10 不可靠，仅补充 |
| **datasets：MNBVC-judgment** | 10 份相邻类，严格案由 5 份 | 994 个分片、124.46GB，可线性抽样 | 高（hf-mirror 静态 Range） | 无 / 免 / 免费 | 已下 23MB；扩展按 6MB/分片前缀；2022–2023 旧数据、未匿名 |
| **datasets 补充：pandalla** | 1 份 | 200 条总量 | 高 | 无 / 免 / 免费 | 不能单撑 |
| **mediation：多源调解案例** | 11 份核心（非判决书） | 可跨源到 10–20 | 中；链接易失效 | 无 / 免 / 免费 | 只能补第 2/3 项 |

补充说明：

- 人民法院案例库 401、最高法公报 302 死循环、chinacourt 证书过期，均为 0；维基文库只在探测记录里被提及，未实测保存到本地，不计入。
- 四条路径都没有付费项；唯一需要账号的是裁判文书网，而它即使有账号也未必能下载。
- 探测报告称“1s 连查第 4 次 404、5s 后恢复”，该细节未在已保存的日志中复现；保守按 3–5 秒/请求执行，成本只多一两分钟。
- 上海站点对姓名做了匿名化，个别句子留有“住在，”式空缺，这是源数据本身如此，不是抽取丢失；沪0116 实体是漏水损害赔偿，但案由登记为相邻关系纠纷，若要按实体严格筛，换一份即可。
- MNBVC 原文含真实姓名、公司名称和统一社会信用代码（已抽查），只能本地内部评测，不能进提交包或演示数据。

---

## 3. 推荐组合与断源预案

**主源：上海法院网**

- 抓 12 份一审（10 必需 + 2 缓冲），保存 HTML 原件 + UTF-8 txt + manifest，建议加 sha256 校验。
- 解析器必须支持变体：`原告……向本院提出诉讼请求`、`被告答辩称/共同辩称`、`本院经审理认定事实如下`、`本院认为`、`判决如下`；二审另加 `上诉请求`。

**备源 A：MNBVC-judgment**

- 本地已有 10 份相邻类判决，其中 5 份严格案由；需要更多严格案由时，继续抽 6MB 分片前缀即可，不依赖上海。
- 不把 124.46GB 全量下载作为前提；本次 23MB 已解析 14,918 条，证明抽样可行。

**备源 B：资阳雁江法院**

- 已保存到本地 1 份，全站 396 份，单院且首页未见相邻关系，只能补充，不能承担 10 份。

**调解案例**

- 11 份核心、23,367 汉字，用于 3 个调解方案、让步曲线和角色扮演种子；不要用于判决五段解析、裁判倾向或争点 F1 回测。

**如果主源明天挂了**

- Phase 0 是一次性离线语料，已保存到本地的 10–12 份不受影响，不需要实时源。
- 需要补新判决：先 MNBVC（本地/镜像，最稳），再资阳；不要回到裁判文书网。
- 上海站点若改版：参数可从 `flws_list_new.jsp` 的 JS 重新提取，已有脚本和 HTML 存档可对照，改造成本低。

---

## 4. 需要用户本人做的事

1. **访谈 3 名调解员**：Phase 0 第 4 条硬条件，要求至少 2/3 说“庭前会用”并能说出具体用法。这是唯一完全无法由我替代的环节，也是 Phase 0 真正的关键点。
2. **填 MaaS 密钥**到 `.env`（可从 `labtime-justice/ai/.env` 取同样的值）。
3. **合规拍板**：MNBVC 原文含真实姓名、公司名称和统一社会信用代码，只能内部评测，不能进比赛提交包或对外演示；上海文书已匿名化。比赛规则是否允许公开判决书语料，需要你确认。
4. **如果坚持要裁判文书网原件**：只能你本人注册、实名认证，并按当事人/代理人姓名匹配下载（站点 JS 明确 code 2/3）；我不做 WAF 逆向，也不建议为 Phase 0 这么做。
5. **3 个手工方案的金额和双方底线最终由你拍板**，草稿我可以写。

上海法院网的抓取不需要你参与，我可以直接跑脚本。

---

## 5. 一句话判断

**第一关过得了：上海法院网今天就能补到 10 份以上一审相邻关系纠纷判决书，本地也已有 10 份严格案由全文，不需要登录、破解 WAF 或花钱；Phase 0 真正会卡死的是 3 名调解员访谈，不是数据。**

---

## 各路径核验明细

### wenshu

- 核验结论：**CONFIRMED**
- 是否真判决书：True / 是否相邻关系：True / 字数 6640
- 实际段落标记：['诉称', '辩称', '经审理查明', '本院认为', '判决如下', '诉讼请求', '上诉请求', '认定事实']
- 核验问题：核验通过：9 个声称的文件全部真实存在且非空；3 份 .txt 均为完整判决书正文（当事人、审理经过、裁判理由、主文俱全），不是登录页/壳页/摘要。HTML 去标签后 100% 覆盖对应 .txt；在线匿名复核 hshfy 两案分别返回 12826/17913 字节、zyyj 返回 28157 字节，与落盘 HTML 同尺寸且正文一致（沪0116 的 nrtxt 正文 1470 字正好等于其 txt 非空白字符数）。逐份字数：zyyj 1492、沪02 3760、沪0116 1388（去掉末尾换行后的字符数，与 meta 一致；原始 .txt 含末尾换行为 1493/3761/1389，合计 6640）。段落标记实测：资阳=诉称×2/辩称×2/经审理查明×1/本院认为×1/判决如下×1；沪02=上诉请求×3/辩称×2/诉讼请求×4/认定事实×2/经审理查明×1/本院认为×1/判决如下×1；沪0116=诉讼请求×3/答辩称×1（“辩称”仅作为“答辩称”子串出现）/经审理查明×1/本院认为×1/判决如下×1，上海两份无“诉称”。三案正文均写明“相邻关系纠纷”（沪02 为违章搭建/开窗/排烟/通行，沪0116 为楼上漏水，资阳为渗漏水），属相邻关系纠纷。阻塞陈述属实：现场匿名 POST https://wenshu.court.gov.cn/website/parse/rest.q4w 仍返回 HTTP 200 与 {"code":9,"description":null,"secretKey":null,"result":null,"success":false}，响应带 WZWS-RAY；保存的列表/详情 index.js 均为 "loginFlag": true；rmfyalk_search_resp.json 为 {"msg":"未登录","code":401}；gongbao_headers.txt 显示连续 302 到 / 的死循环。小瑕疵/未独立证实：①meta 字数比 .txt 字符总数少 1，仅是末尾换行口径；②自述的“采光119/通行158/排水117”“page2 30条”“1s 第4次404”未在落盘日志中找到可复现记录（484 条与资阳396 已分别由 hshfy_list_fragment.html、zyyj_catalog.html 证实）；③沪0116 实体为漏水损害赔偿，但案由/文书均登记为相邻关系纠纷；④目录名为 wenshu，实际正文来自 zyyj/hshfy，自述已如实披露。核心主张成立。

<details><summary>探测自述</summary>

{
  "source": "中国裁判文书网 wenshu.court.gov.cn（本体未取得正文：登录墙 + 匿名 API code 9）；实际全文来源：资阳市雁江区人民法院 www.zyyjcourt.gov.cn、上海法院网 www.hshfy.sh.cn",
  "accessed": true,
  "fulltext_obtained": true,
  "method": "【裁判文书网本体（未取得正文）】\n1) GET https://wenshu.court.gov.cn/ -> 200, 22309 B，响应头 WZWS-RAY: 1129-1792603016.424-w-waf01yzm（每个响应都有）。\n2) GET /website/wenshu/181217BMTKHNT2W0/index.html?s8=04 -> 200，但只是 shell；该页 index.js 的 $page 配置 \"loginFlag\": true。\n3) POST /website/parse/rest.q4w，Content-Type: application/json，body {\"pageId\":\"181217BMTKHNT2W0\",\"s8\":\"04\",\"sortFields\":\"\",\"ciphertext\":\"\",\"pageNum\":1,\"pageSize\":5,\"queryCondition\":[{\"key\":\"s11\",\"value\":\"相邻关系纠纷\"}],\"cfg\":\"com.lawyee.judge.dc.parse.dto.SearchDataDsoDTO@queryDoc\",\"wh\":\"\"} -> HTTP 200 {\"code\":9,\"description\":null,\"secretKey\":null,\"result\":null,\"success\":false}。\n4) 带首次响应的 SESSION cookie 重试、ciphertext 改为 \"abc123\" 重试，仍 code 9；POST /down/isDown docId=test -> {\"msg\":\"文书解码失败，无法下载!\",\"code\":1}。\n5) 详情页 /website/wenshu/181107ANFZ0BXSK4/index.html 的 index.js 同样 \"loginFlag\": true；下载逻辑注释：code 2=未实名认证无法下载，code 3=姓名与当事人/代理人不符不能下载。\n6) 前端 strToBinary.js 的 cipher()：timestamp + salt(24) + iv(yyyyMMdd) 做 DES3，再转二进制串；登录页 181010CARHS5BS3C/index.js 是 账户(邮箱) + 密码 + 图形验证码(/code/image)。未运行任何第三方代码。\n\n【实际取得全文的正规替代源】\nA) 资阳：GET http://www.zyyjcourt.gov.cn/details.aspx?id=804，仅 UA，无 cookie/登录，UTF-8；正文在 <span id=\"lbl_content\">；抽取脚本 scripts/probe/extract_saved_judgments.py。\nB) 上海：GET https://www.hshfy.sh.cn/shfy/web/cpws.html（无 cookie）-> POST https://www.hshfy.sh.cn/shfy/gweb2017/flws_list_content_c.jsp，application/x-www-form-urlencoded，中文按站点 JS 做两次 URL 编码，字段 fydm=0&ajlb=民事&wslb=判决书&ay=相邻关系纠纷&jarqks=2024-01-01&jarqjs=2026-10-21&pagesnum=1；响应 GB18030，含 showone('pa')；GET https://www.hshfy.sh.cn/shfy/gweb2017/flws_view.jsp?pa=<pa>，跟随 302 到 /shfy/web/flws_view.jsp?pa=<pa>，正文在 <P class=\"nrtxt\">。\n复现脚本：D:\\agent-project\\jieling-shapan\\scripts\\probe\\probe_wenshu.py、probe_hshfy.py、probe_hshfy_list.py、extract_saved_judgments.py；证据日志同目录：wenshu_probe_anon.log、wenshu_post_resp.txt、hshfy_list_probe.log。",
  "files_saved": [
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\wenshu\\zyyj_2014_雁江民初2170号_王文林与陈艳都玉英相邻关系纠纷一审民事判决书.txt",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\wenshu\\zyyj_2014_雁江民初2170号_王文林与陈艳都玉英相邻关系纠纷一审民事判决书.html",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\wenshu\\zyyj_2014_雁江民初2170号_王文林与陈艳都玉英相邻关系纠纷一审民事判决书.meta.json",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\wenshu\\hshfy_2025_沪02民终10404号_王某与苏某戴某相邻关系纠纷二审民事判决书.txt",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\wenshu\\hshfy_2025_沪02民终10404号_王某与苏某戴某相邻关系纠纷二审民事判决书.html",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\wenshu\\hshfy_2025_沪02民终10404号_王某与苏某戴某相邻关系纠纷二审民事判决书.meta.json",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\wenshu\\hshfy_2025_沪0116民初12005号_俞某与廖某相邻关系纠纷一审民事判决书.txt",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\wenshu\\hshfy_2025_沪0116民初12005号_俞某与廖某相邻关系纠纷一审民事判决书.html",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\wenshu\\hshfy_2025_沪0116民初12005号_俞某与廖某相邻关系纠纷一审民事判决书.meta.json"
  ],
  "sections_found": [
    "诉称",
    "辩称",
    "经审理查明",
    "本院认为",
    "判决如下",
    "上诉请求",
    "诉讼请求"
  ],
  "can_scale": "裁判文书网本体：不能（匿名拿不到列表/正文；登录后下载还要实名 + 当事人/代理人匹配）。上海法院网：能稳定拿 10+ —— 2024-01-01~2026-10-21、案由=相邻关系纠纷、文书类别=判决书 共 484 条，30 条/页，page2 实测正常返回 30 条；全文检索子类 采光 119、通行 158、排水 117；已成功取 3 份全文。需控频：连续 1s 查询第 4 次返回 404，间隔 5s 后恢复，建议 ≥3-5s/请求。资阳雁江法院：共 396 份文书，单院且首页未见相邻关系，凑 10 份不可靠。",
  "blockers": "裁判文书网：① 登录墙（列表页/详情页 $page.loginFlag=true；匿名 POST /website/parse/rest.q4w 恒返回 code 9，带 SESSION 或 dummy ciphertext 也一样）；② 站点 JS 定义下载 code 2=未实名认证、code 3=姓名与当事人/代理人不符；③ 每个响应都有 WZWS-RAY（动态 WAF），静态页可过，但登录/查询流程仍需浏览器 JS；④ 前端 ciphertext=DES3(timestamp,salt,iv=yyyyMMdd)+binary 混淆。人民法院案例库：/cpws_al_api/api/cpwsAl/search 返回 401 未登录。最高法公报 gongbao.court.gov.cn：WZWS 302 死循环。中国法院网 chinacourt.org：证书过期，chinacourt.cn 的裁判文书入口只链回 wenshu。",
  "notes": "结论：裁判文书网对全文的实际开放 = 必须登录。未登录时列表/详情页配置均为 loginFlag=true，API 一律 code 9；登录页是邮箱+密码+图形验证码。登录后“查看”可能可用，但“下载”还要实名认证，且系统校验姓名与当事人/代理人匹配（code 2/3）——普通公众即使注册也未必能下载。公开范围还受依法不公开案件与上网政策影响，不能当成全量公开库。\n\nWAF 判断：WZWS-RAY 每个响应都有，但静态页 200、API 也能到达应用层返回 JSON，说明这次第一道墙不是 WAF 验证码，而是登录墙 + 前端 ciphertext。没有账号，破了瑞数也拿不到正文；不建议为 Phase 0 逆向。公开资料（2025-2026 CSDN/V2EX 瑞数6 实战）显示要补 Node/jsdom 环境、过双 Cookie+指纹+动态 VMP，且从业者原话“隔一段时间就更新，一更新就报废”，维护是无底洞。\n\n五段差异：资阳 2014 判决书字面含 诉称/辩称/经审理查明/本院认为/判决如下 全部五个（诉称×2、辩称×2、其余各×1，正文 1,492 字）；上海 2025 两份用“诉讼请求/上诉请求”代替“诉称”（1,388/3,760 字，其余四个标记齐全）。解析器要兼容两套写法。\n\n替代源排序：上海法院网（官方、免登录、全文、484 条相邻关系，可凑 10 份）> 资阳雁江法院（官方、免登录、全文，但仅 396 份文书，适合补充）> 维基文库（检索到多份从文书网导入的相邻关系判决，第三方转载，作最后备份）> 人民法院案例库（401）/最高法公报（302 死循环）不可用。\n\n操作注意：wenshu robots.txt 对主流搜索引擎 Allow /、Disallow /?；对部分垂直爬虫 Disallow /。未运行任何第三方代码；GitHub raw README 连接被重置，未 clone、未 pip install。所有脚本和日志在 D:\\agent-project\\jieling-shapan\\scripts\\probe\\，判决文书在 D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\wenshu\\。"
}

</details>

### court-sites

- 核验结论：**CONFIRMED**
- 是否真判决书：True / 是否相邻关系：True / 字数 10011
- 实际段落标记：['诉讼请求（即“诉称”段落，字面“诉称”未出现，3/3 篇）', '辩称（3/3 篇，其中 1 篇同时用“答辩称”）', '经审理查明（2/3 篇）', '本院经审理认定事实如下（1/3 篇）', '本院认为（3/3 篇）', '判决如下（3/3 篇）', '审判员（3/3 篇）', '书记员（3/3 篇）', '裁判日期（3/3 篇）']
- 核验问题：核心结论全部核实为真。8 个声称落盘的文件均存在且非空；三份 .txt 与各自 HTML 中 wsTable 表格的抽取文本逐字符完全一致（1455 / 1597 / 6959 字，合计 10011），都是完整判决书：法院名、案号、当事人、诉讼请求、答辩、查明事实、本院认为、判决主文、审判员/书记员/裁判日期齐全，不是登录页/报错页/摘要壳。三案案由均为相邻关系纠纷：沪0116 为楼上漏水致损赔偿、沪0101 为楼道隔断门加锁妨碍通行、沪0115 为卫生间/阳台渗漏水修复。实拨验证通过：GET flws_view.jsp?pa=… 先 302 到 /shfy/web/flws_view.jsp 再 200（12826 字节，与存档同尺寸，正文逐字一致，仅页面内一处随机 token 不同）；POST flws_list_content_c.jsp 的响应与存档 search 页 MD5 完全相同（b1709ffa1f15193eda73a89e6e0d7182），显示“共有数据1890条”、15 行，三个案号的 pa 与 manifest 完全吻合；民事文书库页面确实写着“现有文书1449878篇”。次要瑕疵（不影响交付物）：1) “127 页”算错，站内末页链接是 goPage('126')，1890/15=126 页；2) 三篇正文都没有字面“诉称”二字，实际写作“原告…向本院提出诉讼请求”，manifest 的 sections 按变体正则标为“诉称”，agent 在 notes 第 3 条已如实说明；3) 阻塞项个别措辞不准——chinacourt.org 实测是 TLS 证书过期（SEC_E_CERT_EXPIRED）而非 DNS 不解析（https 确实不可用）；zjsfgkw.cn 是 https 连接超时、http 返回 200 的 4.6KB 占位/错误页而非单纯超时；bjcourt 521（Jiasule）、wenshu 首页 200 但检索返回 code 9、gongbao WAF 拦截均属实；4) 源站自身对门牌/姓名做了匿名化，个别句子留下“住在，”式空缺（如前案“原告为星愉湾小区的业主，住在，…”），系源数据如此，非抽取丢失。

<details><summary>探测自述</summary>

{
  "source": "上海市高级人民法院网 裁判文书库（www.hshfy.sh.cn）",
  "accessed": true,
  "fulltext_obtained": true,
  "method": "主源（成功）：上海市高级人民法院网。1) GET https://www.hshfy.sh.cn/shfy/web/cpws.html 进入“民事文书库”。2) 列表由 AJAX 加载：POST https://www.hshfy.sh.cn/shfy/gweb2017/flws_list_content_c.jsp，表单 fydm=&ah=&ay=<案由>&ajlb=<民事>&wslb=<判决书>&title=&jarqks=&jarqjs=&qwjs=&wssj=&yg=&bg=&spzz=&flyj=&pagesnum=1&zbah=。该站 JS 对每个值做了 encodeURI(encodeURI())，因此中文需二次 URL 编码（ay=相邻关系纠纷 -> %25E7%259B%25B8...；ajlb=民事 -> %25E6%25B0%2591%25E4%25BA%258B；wslb=判决书 -> %25E5%2588%25A4%25E5%2586%25B3%25E4%25B9%25A6）。请求头：Chrome UA、Referer=https://www.hshfy.sh.cn/shfy/gweb2017/flws_list_new.jsp?ajlb=aYWpsYj3D8crCz、X-Requested-With: XMLHttpRequest，带 cookie jar。3) 结果行 onclick=showone('pa')；详情 GET https://www.hshfy.sh.cn/shfy/gweb2017/flws_view.jsp?pa=<urlencode(pa)>，会 302 到 /shfy/web/flws_view.jsp。4) 正文在 <div id=\"wsTable\"> 内的 table 中；原始 HTML 按 GB18030 存盘，再抽 UTF-8 纯文本。脚本：D:\\agent-project\\jieling-shapan\\scripts\\probe\\sh_court_fetch.py（urllib 标准库，串行，1.5s 间隔，MAX_DOCS=3）。\n失败/受阻的尝试：chinacourt.org 的 https DNS 不解析，http 跳到 chinacourt.cn 可访问，但站内搜索 /article/essearch.shtml 需腾讯验证码 ticket；bjcourt.gov.cn 主域 521（Jiasule JS WAF），bjgy.bjcourt.gov.cn 可访问但案例是改写稿；wenshu.court.gov.cn 首页 200，检索/下载需手机号注册登录；gongbao.court.gov.cn 的“裁判文书选登”可出完整判决，但检索相邻关系无结果、随后 502/491 限流；zjsfgkw.cn 连接超时；gzcourt.gov.cn/gdcourts.gov.cn/jsfy.gov.cn 只发典型案例，裁判文书外链 wenshu；ws.hncourt.gov.cn 连接失败/404。",
  "files_saved": [
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\court-sites\\shanghai-court\\（2025）沪0116民初12005号_俞某与廖某相邻关系纠纷一审民事判决书.html",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\court-sites\\shanghai-court\\（2025）沪0116民初12005号_俞某与廖某相邻关系纠纷一审民事判决书.txt",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\court-sites\\shanghai-court\\（2025）沪0101民初6309号_范某等与程某等相邻关系纠纷一审民事判决书.html",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\court-sites\\shanghai-court\\（2025）沪0101民初6309号_范某等与程某等相邻关系纠纷一审民事判决书.txt",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\court-sites\\shanghai-court\\（2025）沪0115民初24710号_郭某与戴某等相邻关系纠纷一审民事判决书.html",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\court-sites\\shanghai-court\\（2025）沪0115民初24710号_郭某与戴某等相邻关系纠纷一审民事判决书.txt",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\court-sites\\shanghai-court\\manifest.json",
    "D:\\agent-project\\jieling-shapan\\corpus\\raw\\probe\\court-sites\\shanghai-court\\search_相邻关系纠纷_判决书_p1.html"
  ],
  "sections_found": [
    "诉称",
    "辩称",
    "经审理查明",
    "本院认为",
    "判决如下"
  ],
  "can_scale": "能，余量很大。同一查询（案由=相邻关系纠纷、文书类别=判决书）返回 1,890 条（127 页 × 15，2026-10-21 实测），详情页公开无需登录。按页取“民初”一审即可稳定拿到 10 份以上；本次因单源上限只落 3 份。翻页只需把 POST 的 pagesnum 改成 2..127。个别列表项详情会 404（可能已下架），脚本已设计为跳过并继续。",
  "blockers": "主源无阻塞（公开、无登录、无验证码）。其他法院站：中国法院网搜索需腾讯验证码；北京法院网主域 521（Jiasule JS WAF）；中国裁判文书网需手机号注册登录；浙江法院公开网连接超时；广东/江苏/河南法院网无独立裁判文书库（外链 wenshu 或只发典型案例）；最高法公报检索被 WAF 502/491 限流。",
  "notes": "1) 上海库民事文书共 1,449,878 篇；按“案由=相邻关系纠纷 + 文书类别=判决书”检索得 1,890 条，可定向搜相邻关系，详情公开。2) 本次 3 份均为一审（民初），法院为金山、黄浦、浦东；正文 1,455/1,597/6,959 字，首部、诉辩、查明、说理、主文、审判员/书记员/日期齐全。3) 关键解析坑：上海一审判决通常不写“原告诉称”四字，而写“原告XX向本院提出诉讼请求”；辩称常为“被告答辩称/共同辩称”；查明常为“经审理查明”或“本院经审理认定事实如下”。按字面“诉称”匹配会漏，manifest 的 section_detail 已按变体正则判定。4) 上海站对姓名/公司名做匿名化（王某、某公司），适合做语料。5) 中国法院网案例栏目是指导案例/通讯（裁判要点/相关法条/基本案情），不是判决书原文，例：https://www.chinacourt.cn/article/detail/2020/01/id/4772002.shtml 。6) 北京法院网“京典案例”是人民法院案例库写法（【基本案情】【裁判理由】），不是五段原文，例：https://bjgy.bjcourt.gov.cn/article/detail/2026/10/id/9521647.shtml ；其“裁判文书”直接外链 wenshu。7) 最高法公报“裁判文书选登”单篇确实是完整判决（抽查 http://gongbao.court.gov.cn/Details/8c8f15120deec92d42b9a24b27d261.html ，含上诉请求/辩称/查明/本院认为/判决如下），但栏目以商事、知产为主，未找到相邻关系。8) 未 clone、未安装、未执行任何第三方代码；只读公开页面及其 JS 以还原请求参数。"
}

</details>

### datasets

- 核验结论：**CONFIRMED**
- 是否真判决书：True / 是否相邻关系：True / 字数 44474
- 实际段落标记：['诉称（实际多为“向本院提出诉讼请求”，少数用“诉称”）', '辩称', '经审理查明（实际含“本院认定的事实如下”“本院认定如下”“认定如下事实”“经审理认定”“认定事实如下”等变体）', '本院认为', '判决如下', '尾部审判员/书记员落款（10份精选均有）']
- 核验问题：核心结论：38个声称落盘的文件全部存在（0缺失）；10份精选判决均为真实、完整的法院民事判决书全文（非登录页/报错页/搜索摘要/空壳），五段齐全且尾部均有审判员/书记员落款；10份正文合计44,474字（单份2,082–11,618字：京0113民初25840=11,618、津0112民初1545=5,483、津0112民初1548=5,484、苏0508民初5721=4,035、豫1725民初1399=3,731、陕0826民初956=2,082、京0113民初18109=2,333、川1024民初1265=2,305、湘1003民初2131=5,188、晋0426民初416=2,215）。16份抽取文本归一化后均能在原始分片记录中逐字完整找到（归一化长度与原始记录相等），source_shard与manifest一致，排除手写伪造。原始数据核验：008全量10,448,003B=6,324条；009/010各取6,291,456B前缀分别解出5,036/3,558条，合计14,918条，与自述完全一致；相邻关键词+“判决如下”按案号去重恰为16份。HF API复核：994个data/*.jsonl.gz分片、008远端大小=10,448,003B、009/010总大小=122,609,775/122,346,280B、MNBVC卡MIT、pandalla卡apache-2.0且远端=本地3,946,466B，均吻合。\n\n需注意的次要问题（不影响“文件真实且为判决书全文”的结论）：(1) 10份中严格案由为“相邻关系纠纷”的只有5份（京0113民初25840、豫1725民初1399、陕0826民初956、湘1003民初2131、晋0426民初416）；其余为相邻采光日照1份、排除妨害（涉宅基地/相邻通行）2份、建筑物区分所有权（相邻公共通道）2份。agent已在自述中如实披露“严格要求10份全部为相邻关系纠纷案由则只有5份”，若Phase 0硬性要求10份严格案由，需再扫更多分片。(2) 自述“16份相邻类判决”略宽：沪0115（商品房预售合同纠纷）、昌民重字（环境污染责任纠纷）、赣0322（财产损害赔偿纠纷）仅文中提及相邻，并非相邻纠纷；最终10份精选不含这3份，不影响交付。(3) “首段带‘文书内容’前缀”不普遍：008中仅150/6,324条成立；清洗函数已兼容，不影响结果。(4) 网络旁证：hf-mirror可用、huggingface.co超时、raw.githubusercontent.com被reset属实；但github.com本次可达（HTTP 200），与“github.com亦reset”的说法不完全一致，属网络时点差异，不影响取数。(5) 自述的4份截断（粤03、苏1191、沪0115、陕0902）已核实，均未进入10份精选；其余12份尾部签名齐全，与自述一致。(6) MNBVC总大小124.46GB未逐页累加（994分片数量及README“压缩后125GB”已确认，前50片均值与之相符），属未完全复核项。核验脚本与记录在 D:/agent-project/jieling-shapan/scripts/verify/。

<details><summary>探测自述</summary>

{
  "source": "wormtooth/MNBVC-judgment（hf-mirror.com，主源）+ pandalla/chinese_verdict_examples（hf-mirror.com，补充源）",
  "accessed": true,
  "fulltext_obtained": true,
  "method": "环境：D:/python/python.exe -I；脚本全部自写，放在 D:/agent-project/jieling-shapan/scripts/probe/。\n\n1) 搜索：GET https://hf-mirror.com/api/datasets?search=<kw>&limit=N（hf-mirror 通；huggingface.co 不通）。筛出 wormtooth/MNBVC-judgment、pandalla/chinese_verdict_examples。\n2) 读卡/README：GET https://hf-mirror.com/datasets/wormtooth/MNBVC-judgment/raw/main/README.md；GitHub 仓库 README 用 GET https://api.github.com/repos/<owner>/<repo>/readme（Accept: application/vnd.github.raw+json）。github.com、raw.githubusercontent.com、cdn.jsdelivr.net 均 connection reset，故只走 api.github.com 只读，未 clone、未运行任何第三方代码。\n3) 下载（串行，请求间隔 1s，每源≤3 个文件，无并发）：\n   - GET https://hf-mirror.com/datasets/wormtooth/MNBVC-judgment/resolve/main/data/008.jsonl.gz → 200，10,448,003 B（全量）\n   - GET 同路径 data/009.jsonl.gz，Header \"Range: bytes=0-6291455\" → 206，Content-Range: bytes 0-6291455/122609775\n   - GET 同路径 data/010.jsonl.gz，同样 Range → 206，Content-Range: bytes 0-6291455/122346280\n   - GET https://hf-mirror.com/datasets/pandalla/chinese_verdict_examples/resolve/main/verdicts_200.jsonl → 200，3,946,466 B\n4) 解析：全量 gzip 用 gzip.open；Range 片段用 zlib.decompressobj(31) 解到最后一个完整行；JSONL 逐行 json.loads；正文取 段落[].内容（MNBVC）或 文书内容（pandalla），清理 &#xa0; 和首部“文书内容”前缀。\n5) 筛选/去重/切段：正文含 相邻关系/相邻通行/相邻排水/相邻采光 且含“判决如下”；按案号去重保留最长文本；正则切 诉称/辩称/经审理查明/本院认为/判决如下，兼容“向本院提出诉讼请求”“本院认定的事实如下”“本院认定如下”“本院审理查明”“本院另查明”“认定如下事实”等实际变体。",
  "files_saved": [
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/008.jsonl.gz",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/009_head.jsonl.gz",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/010_head.jsonl.gz",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/pandalla_verdicts/verdicts_200.jsonl",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/manifest.json",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2015）昌民重字第3号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2019）京0113民初25840号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2019）沪0115民初59968号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2019）津0112民初1545号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2019）津0112民初1548号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2019）津0112民初1563号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2019）粤03民终16167号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2019）苏0508民初5721号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2019）豫1725民初1399号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2019）赣0322民初1754号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2019）陕0826民初956号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2020）京0113民初18109号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2020）川1024民初1265号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2020）湘1003民初2131号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2020）苏1191民初1324号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/mnbvc_judgment/extracted/（2020）陕0902民初3351号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/pandalla_verdicts/extracted/（2021）晋0426民初416号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/（2019）京0113民初25840号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/（2019）津0112民初1545号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/（2019）津0112民初1548号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/（2019）苏0508民初5721号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/（2019）豫1725民初1399号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/（2019）陕0826民初956号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/（2020）京0113民初18109号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/（2020）川1024民初1265号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/（2020）湘1003民初2131号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/（2021）晋0426民初416号.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/selection.json",
    "D:/agent-project/jieling-shapan/scripts/probe/dataset_search.py",
    "D:/agent-project/jieling-shapan/scripts/probe/download_file.py",
    "D:/agent-project/jieling-shapan/scripts/probe/scan_judgments.py",
    "D:/agent-project/jieling-shapan/scripts/probe/extract_cases.py",
    "D:/agent-project/jieling-shapan/scripts/probe/curate_cases.py"
  ],
  "sections_found": [
    "诉称（实际多为“向本院提出诉讼请求”，少数用“诉称”）",
    "辩称",
    "经审理查明（实际标记还包括“本院认定的事实如下”“本院认定如下”“本院审理查明”“本院另查明”“认定如下事实”）",
    "本院认为",
    "判决如下"
  ],
  "can_scale": "能，且已验证可拿到 10 份以上。MNBVC-judgment 共 994 个 data/*.jsonl.gz 分片、压缩后 124.46 GB，抽样密度约 648 条/MB；本次只取 23.0 MB（008 全量 10.4MB + 009/010 各 6MB Range）就解析 14,918 条，提取 16 份相邻类判决且五段全部可切出，其中 12 份尾部有审判员/书记员签名。再对其它分片重复 6MB Range 抽样即可线性扩充，不需要下 124GB 全量。pandalla 只有 200 条、仅 1 份相邻关系，不能单独支撑 10 份，只适合做结构化字段的补充。",
  "blockers": "MNBVC 主源无阻塞（hf-mirror 可下，Range 返回 206）。其它：github.com / raw.githubusercontent.com / cdn.jsdelivr.net 连接被 reset，只能走 api.github.com 读 README；GitHub 搜索 API 限 10 次/分钟，实测触顶一次 403；xintelaiya/wenshu_ms_dataset、bupt/LawDataset-BUPT 为 gated 需登录；cncases/cases 的 8500 万份原始数据是 102GB BT 种子、需 320GB 磁盘，未下载；CAIL2018 与 RCLD 均为刑事；DISC-Law-SFT 是 403K 条 SFT QA，不含判决书全文；CHATLAW/* 无 README、未验证。",
  "notes": "【主源】wormtooth/MNBVC-judgment（https://hf-mirror.com/datasets/wormtooth/MNBVC-judgment）\n- 数据集名/来源：MNBVC 项目的裁判文书清洗语料；清洗代码 github.com/wormtooth/MNBVC-judgment（只读 README，未 clone/运行）。数据源为中国裁判文书网两份镜像（2022 HF 源 + 2023 百度网盘源），已去重、还原乱码。\n- 许可证：HF dataset card 标注 MIT；底层裁判文书内容另有官方使用条款，建议仅项目内部 Phase 0 使用、保留出处、不再分发。\n- 总量：994 个 data/*.jsonl.gz，压缩后 124,463,501,762 B ≈ 124.46 GB；README 称清洗后 491GB、压缩后 125GB；条数未公布，按本次抽样约 648 条/MB 粗估约 8000 万条。\n- 字段结构：每行一个 JSON：文件名(案号)、是否待查文件、是否重复文件、文件大小、simhash、最长段落长度、段落数、去重段落数、低质量段落数、段落[{行号,是否重复,是否跨文件重复,md5,内容}]、拓展字段、时间(YYYYMMDD)。正文在 段落[].内容（首段带“文书内容”前缀）；无案由字段，需全文关键词过滤。\n- 有没有相邻关系纠纷：有，已实测。抽样 14,918 条（008 全量 6,324 + 009 前 5,036 + 010 前 3,558）→ 提取 16 份唯一案号相邻类民事判决，五段全部可切出。案由明确为“相邻关系纠纷”的 5 份：京0113民初25840、粤03民终16167、豫1725民初1399、陕0826民初956、湘1003民初2131；另有相邻采光日照 1、相邻损害防免 1、排除妨害 2、建筑物区分所有权（相邻通行）3、其它适用相邻规则 4。严格“相邻关系纠纷”占比约 5/14,918≈0.034%，相邻类约 0.11%。\n- 完整性：16 份中 12 份尾部有审判员/书记员签名；粤03、苏1191、沪0115、陕0902 四份尾部疑似源数据截断（五段仍在，已保留在 extracted，但不进精选 10 份）。\n\n【补充源】pandalla/chinese_verdict_examples（https://hf-mirror.com/datasets/pandalla/chinese_verdict_examples）\n- 许可证 apache-2.0；200 条、3.9MB；字段：标题、审理法院、案件类型、网页链接、案号、审理程序、裁判日期、发布日期、文书内容、当事人、案由、法律依据、裁判年份、裁判月份、唯一版权微信、文书类型、前言、事实、推理、判决、结尾。\n- 含 1 份“相邻关系纠纷”（2021）晋0426民初416号，五段齐全、尾部完整。\n\n【现成 10 份】D:/agent-project/jieling-shapan/corpus/raw/probe/datasets/neighbor_cases_10/ 下已放 10 份五段齐全且尾部完整的相邻类判决：5 份案由=相邻关系纠纷（豫1725、陕0826、京0113-25840、湘1003、晋0426）+ 相邻采光日照 1 + 排除妨害 2 + 建筑物区分所有权（相邻通行）2；selection.json 逐份记录案由与五段标记。若严格要求 10 份全部是“相邻关系纠纷”案由，本次抽样只有 5 份，需要再扫更多 MNBVC 分片或换源。\n\n【已排查未采用】CAIL2018（china-ai-law-challenge/cail2018，MIT）与 RCLD（CAIL2018 派生）均为刑事；DISC-Law-SFT（apache-2.0，403K 条）是 SFT QA/判决预测，不含判决书全文；xintelaiya/wenshu_ms_dataset、bupt/LawDataset-BUPT 需登录；cncases/cases（MPL-2.0，中国裁判文书网本地搜索）原始数据为 8500 万份/102GB BT 种子，未下；CHATLAW/* 无 README；GitHub 命中的多为爬虫/模型仓库，不提供现成民事全文。"
}

</details>

### mediation

- 核验结论：**PARTIAL**
- 是否真判决书：False / 是否相邻关系：True / 字数 23367
- 实际段落标记：['案情简介', '基本案情', '调解过程', '调解结果', '处理结果', '案例点评', '案件点评', '调解心得', '处理方式方法', '解纷依据', '解纷要旨', '办案心得', '专家点评', '诉称（正文内动词，非标题）', '辩称（正文内动词，非标题）']
- 核验问题：所有 25 个 files_saved 路径均真实存在且非空；12 份补充 txt 也都在。11 份核心 txt 合计 23,367 个汉字（逐份 1,162–3,334），与自述完全一致；全部 23 份案例 txt 合计 38,837 汉字（含 1 份重复）。内容核验：均为真实的官方人民调解/入库调解案例全文（青海法网、甘肃法院网、宁夏法院网 PDF、人民法院报、长宁区政府、新县、承德、开封等），有案情、调解过程、结果、点评等完整段落，无登录页/报错页/搜索摘要/空壳。抽样重新 curl 5 个 URL（qh 43,843B；rmfyb 11,555B；shcn 13,442B；nxfy 18,829B；nxfy PDF 334,160B），与落盘文件字节数逐一相同，证明是真实抓取而非编造。阻塞核实属实：alk Detail 返回 404（548B）；www.12348.gov.cn 200 但原文"调解"出现 0 次（Angular SPA）；tiaojie.court.gov.cn 200 仅平台统计/调解指南/调解员风采，无案例正文；chinacourt.org curl 报 SEC_E_CERT_EXPIRED；www.legalinfo.gov.cn 20 秒超时 000；legalinfo.moj.gov.cn 200 154,016B。补充 12 份中含重复也属实：court_ln_kangping_uncle 与 rmfyb_chen_uncle 同为入库编号 D2025-161-1-042-260。

关键问题：这不是判决书。全部 txt 中"经审理查明/本院认为/判决如下/裁判结果"命中 0 次；"诉称""辩称"各只出现 1 次且均为正文内动词（"李某等诉称"、"其辩称…"），不是【诉称】【辩称】段落标题，不能当作判决书结构。因此不能用于验证判决书五段解析、裁判倾向或争点 F1。自述本身对此是诚实的（notes 明确 fulltext_obtained 指调解案例、非判决书），其"拿到全文"在调解案例范围内成立，故按工作流"判决书全文"口径只能判 PARTIAL。另：_manifest.json 中的 ah_12348_huainan_case.txt 仅 65 汉字，是失败抓取残留，未计入 core，不构成虚报。

<details><summary>探测自述</summary>

{
  "source": "多源官方人民调解案例：12348青海法网(qh.12348.gov.cn)、上海长宁区政府(shcn.gov.cn)、甘肃法院网(chinagscourt.gov.cn)、宁夏法院网(search.nxfy.gov.cn)、人民法院报(rmfyb.com)、新县政府(hnxx.gov.cn)、承德市自然资源和规划局(zrgh.chengde.gov.cn)、开封市司法局(sfj.kaifeng.gov.cn)、湖南司法厅(sft.hunan.gov.cn)、吉林高院/南阳中院/甘南法院等",
  "accessed": true,
  "fulltext_obtained": true,
  "method": "全部用 Git Bash 里的 curl 串行抓取，每条间隔 sleep 1；未登录、未执行任何第三方代码。请求头统一为 -A \"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36\"，参数 -L --max-time 40。\n\n成功路径（正文均为原始 HTML，UTF-8）：\n1) 12348青海法网栏目页 GET https://qh.12348.gov.cn/pub/qhfw/rmtj/dxal/（静态，10条/页）；正文形如 https://qh.12348.gov.cn/pub/qhfw/rmtj/dxal/202012/t20201230_53023.html、.../202003/t20200304_28058.html、.../202012/t20201230_53030.html。\n2) 上海长宁区政府 https://www.shcn.gov.cn/col8211/20251121/1301706.html 与 .../1301711.html。\n3) 甘肃法院网 https://www.chinagscourt.gov.cn/Show/104971。\n4) 宁夏法院网 http://search.nxfy.gov.cn/zwzjfy/zwzyxwzx/zwzyjcgz/202512/t20251216_5078215.html + 入库案例 PDF http://search.nxfy.gov.cn/zwzjfy/zwzyxwzx/zwzyjcgz/202512/W020251216356002775705.pdf（用本机 pdftotext -enc UTF-8 转文本）。\n5) 人民法院报 https://www.rmfyb.com/mobile/202510/21/article_997456_1391420238_6310503.html。\n6) 新县政府 https://www.hnxx.gov.cn/2023/03-08/157335.html。\n7) 承德自然资源局 https://zrgh.chengde.gov.cn/art/2024/3/28/art_9104_994403.html。\n8) 开封司法局 http://sfj.kaifeng.gov.cn/ssfj/cxqbk/pc/content/content_1805410885703094272.html。\n9) 补充来源：吉林高院 jlfy.e-court.gov.cn/article/detail/2024/10/id/8171118.shtml；南阳中院 nyzy.hncourt.gov.cn/public/detail.php?id=34662；甘南法院 gannan.chinagscourt.gov.cn/Show/98153；东阿县 sdde.gov.cn；沂源县 yiyuan.gov.cn；湖南司法厅 sft.hunan.gov.cn；张家口司法局 sfj.zjk.gov.cn/content.thtml?contentId=222388；岷县政府 minxian.gov.cn；英德市政府 yingde.gov.cn；洛阳市政府 ly.gov.cn；康平法院 sykp.lncourt.gov.cn。全部 URL 记在 _cases.json。\n\n解析：D:/python/python.exe -I D:/agent-project/jieling-shapan/scripts/probe/extract_html.py <html> <txt>（自写、仅标准库）；统计：scripts/probe/summarize_mediation.py。\n\n失败/不通：\n- https://www.12348.gov.cn/ 本次 200，但首页是 Angular SPA，原始 HTML 中\"调解\"出现 0 次；人民调解入口 http://12348.moj.gov.cn/#/... 仍是 SPA，取不到正文。\n- https://alk.12348.gov.cn/Detail?dbID=49&dbName=RTQT&sysID=23118 返回 nginx 404（旧司法行政案例库详情链接已失效）；alk 首页现为\"案例库上报系统\"Vue SPA，疑需登录。\n- https://tiaojie.court.gov.cn/ 200，但只有平台统计、调解指南、调解员风采，无公开案例正文。\n- http://www.legalinfo.gov.cn/ 20 秒超时 000；https://legalinfo.moj.gov.cn/ 200（154KB），首页未找到案例库入口。\n- https://www.chinacourt.org/ TLS 证书过期（SEC_E_CERT_EXPIRED）；zj.12348.gov.cn、jx.12348.gov.cn 连接失败 000。\n- https://www.moj.gov.cn/ 直接 GET 会 302 死循环，需 -c/-b cookie jar 才 200；其人民调解栏目跳到 SPA。",
  "files_saved": [
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/qh_12348_li_linli.html",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/qh_12348_li_linli.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/qh_12348_zhou_mou_linli.html",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/qh_12348_zhou_mou_linli.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/qh_12348_xue_zhajidi.html",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/qh_12348_xue_zhajidi.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/chinagscourt_xu_xianglin.html",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/chinagscourt_xu_xianglin.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/rmfyb_chen_uncle.html",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/rmfyb_chen_uncle.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/nxfy_haiyuan_xianglin.html",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/nxfy_haiyuan_xianglin.pdf",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/nxfy_haiyuan_xianglin.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/gov_hnxx_linli.html",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/gov_hnxx_linli.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/gov_chengde_zhajidi.html",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/gov_chengde_zhajidi.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/shcn_noise_case.html",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/shcn_noise_case.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/shcn_ventilation_case.html",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/shcn_ventilation_case.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/kaifeng_zhajidi.html",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/kaifeng_zhajidi.txt",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/_cases.json",
    "D:/agent-project/jieling-shapan/corpus/raw/probe/mediation/_manifest.json"
  ],
  "sections_found": [
    "案情简介",
    "调解过程",
    "调解结果",
    "案例点评",
    "案件点评",
    "调解心得",
    "基本案情",
    "处理方式方法",
    "处理结果",
    "解纷依据",
    "解纷要旨",
    "办案心得",
    "专家点评",
    "诉称",
    "辩称"
  ],
  "can_scale": "能。本次单会话从 8+ 个不同官方源拿到 11 份核心 + 12 份补充的完整调解案例（核心 23,367 个汉字，每份 1.5k–3.3k），全部是静态 HTML 或 PDF，无登录、无验证码、无付费墙；qh.12348.gov.cn 的\"典型案例\"栏目本身是 10 条/页的分页列表（页面含 createPageHTML），江苏/安徽/四川/广东/湖北等省级 12348 站点首页均返回 200。限制是：单源最多 3 份，凑 10+ 必须跨 4–8 个源；没有统一公开 API（alk 案例库详情已 404），需要先用搜索引擎定位具体文章 URL 再 curl。按本次\"搜索定位 + 串行 1 秒间隔\"的做法，稳定复制 10–20 份没有障碍。",
  "blockers": "1) 司法行政（法律服务）案例库 alk.12348.gov.cn：旧 Detail URL 全部 nginx 404，首页变成\"案例库上报系统\"Vue SPA，公开检索入口疑似下线/需登录。2) 中国法律服务网 www.12348.gov.cn：200 但 Angular SPA，原始 HTML 无案例正文；12348.moj.gov.cn 同样是 SPA。3) 最高人民法院人民法院调解平台 tiaojie.court.gov.cn：200 但只有平台统计、调解指南、调解员风采，无公开案例全文。4) 中国普法网 www.legalinfo.gov.cn 超时；legalinfo.moj.gov.cn 可访问但未找到案例库入口。5) chinacourt.org 证书过期；zj/jx.12348.gov.cn 连接失败。6) 单源 3 份的上限使总量依赖多源拼凑。7) 调解案例本身是\"成功案例\"选编，没有失败/驳回样本，这是语料性质决定的硬缺陷，不是抓取问题。",
  "notes": "【先澄清】fulltext_obtained=true 指拿到 11 份完整人民调解案例全文（另有 12 份补充，其中 1 份重复），不是判决书全文；判决书五段在核心语料中的出现次数：诉称 1、辩称 1、经审理查明 0、本院认为 0、判决如下 0。\n\n【有什么】11 份核心共 23,367 汉字，覆盖：相邻通行 3（青海李某等12户诉肖某砌10米石墙堵路；周某与卓某3.5米通道；宁夏李某等9人诉田某占道，2.5米恢复至3.8米）、相邻排水/用水 2（甘肃许某甲/许某乙土地置换+放弃药材赔偿；新县甘某/严某水管经田，赔偿1500元）、通风采光 1（长宁祝某诉张某违建/花盆/晾衣绳，缓拆+整改）、噪音扰民 1（长宁王某诉楼上李某电脑风扇至凌晨，晚10点后停工+隔音）、宅基地相邻 3（青海薛某被三邻居占1600㎡，补偿95万/20万/40万共155万；上蔡戚某被占1.6m×2m，测量后返还；开封刘某/张某土地重叠，补偿1万元）、建房相邻 1（安溪陈某甲/陈某乙，保持2米间距、放弃5万索赔）。每份都有具体事实、双方立场/诉求、调解员方案、协议结果，多数有金额或尺寸。\n\n【和判决书的差别（缺什么）】\n1. 结构不同：判决书是 诉称/辩称/经审理查明/本院认为/判决如下；调解案例是 案情简介(基本案情)/调解过程(处理方式方法)/调解结果(处理结果)/案例点评(解纷要旨/调解心得)。后三段完全没有对应物。\n2. 事实认定：调解案例的\"事实\"是调解员走访叙述，无举证、质证、证据采信和争议事实认定；判决书的\"经审理查明\"是有证据支撑的法院认定。\n3. 法律推理：案例点评/解纷要旨是编者经验总结或普法说理，不是\"本院认为\"的裁判理由，不能用来检验法律适用。\n4. 结果性质：调解结果是双方合意的协议（金额、期限、道歉、拆除等），不是判项；没有诉讼费负担、上诉权、迟延履行利息。\n5. 元数据：无案号、审理法院、审判人员、裁判日期（只有发布时间），当事人多为化名；判决书这些都有。\n6. 样本偏差：只公开调解成功且被树为典型的案例，没有失败、驳回、反悔、强制执行样本；调解金额受议价和人情影响，不等于依法应得，不能直接当 ZOPA 的 ground truth。\n7. 对抗性：调解常\"背靠背\"，双方主张由调解员转述，缺少判决书里原被告正面交锋的完整主张。\n\n【能不能替代 Phase 0】能替代：案情输入、双方诉求抽取、调解方案生成、让步曲线/打回点、角色扮演种子——\"调解过程\"甚至比判决书更适合看让步与方案，因为判决书不记录谈判过程。不能替代：5.1 的三个回测指标（裁判倾向准确率无判项；争点 F1 无法院归纳的争议焦点；ZOPA 包含率因结果是合意且有选择偏差），也不能验证\"判决书五段解析\"这条工程管线。建议双轨：调解案例练\"方案生成/打回点\"，判决书做\"结果对照\"；若判决书实在拿不到，Phase 0 验收标准应改成\"方案与真实调解协议的一致性 + 调解员盲评\"，不要假装能算裁判倾向。\n\n【质量分层】A 级（11 份核心，见 files_saved）：上述。B 级（事实/结果清楚但为新闻稿或偏题）：court_jl_tonghua_blueberry（相邻通行/排水）、court_hn_xixia_light（采光通风+司法确认裁定书）、gannan_xianglin_drain（有原告认为/被告主张，法院出具调解书）、gov_sd_donge_trees（树木遮阴）、hunan_sft_leak（漏水5户共担）、gov_zjk_linli（堆木料，非典型相邻）、gov_ly_yanshi_land（取土，非严格相邻）。C 级（太薄/匿名化）：gov_minxian_linli、gov_sd_yiyuan_drain、gov_gd_yingde_bamboo、hunan_sft_2024_neighbor。重复：court_ln_kangping_uncle 与 rmfyb_chen_uncle 是同一入库案例 D2025-161-1-042-260，只计 1 份。补充 12 份的 URL/质量说明都在 _cases.json；同目录还有 _manifest.json（每份字符数与段落标记统计）。"
}

</details>

