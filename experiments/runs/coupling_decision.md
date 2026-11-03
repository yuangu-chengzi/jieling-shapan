# 争点绑定 · 负责人裁决

**决定：三个方案都不够好。以 minimal 的工程骨架落地，但取消它“把 B 从有解降为需引入新变量”的核心动作；改为做一个独立的「争点绑定提示层」。**

不选 conservative，不选 graph，也不原样选 minimal。具体是：`_judge_issue` 一行不改，四态不改，金标准 expected 不改；只新增“疑似/明示绑定 + 先问一句 + 人工确认”这一层。

---

## 一、为什么这么定

### 1. 四态不能动，因为它是调解员刚确认过的口径

调解员对五案子评分表勾了 **7/7 全同意**，其中就包括案子 5 的“金额=有解”。他 Q3 说的“给钱的前提是道歉，实际钱也谈不成”，和 7/7 **不矛盾**：

- 7/7 问的是“**单独看这个争点**，桌上现有的东西够不够成交”；
- Q3 说的是“**争点之间可能绑定**，单独有解不等于组合后有解”。

一个 `status` 字段表达不了这两层。把“绑定未确认”塞进 `信息不足`，违反评分表定义（信息不足=有一方压根没表态，而案子 5 双方都谈过钱）；塞进 `需引入新变量`，也违反定义（那是“加一样东西就能成”，而这里缺的是一个确认，不是新变量）。这两种做法都会让调解员按旧定义误读，并且把 7/7 这个唯一的验证结果作废。

**所以：状态只表达独立判断；绑定作为正交维度单独表达。**

### 2. 三个方案各自差在哪

- **minimal**：工程形态最对（只加后处理、不改模型），但判据错。它把“同句共现”直接当“条件”，又把 `需引入新变量` 当成“条件未确认”的容器；触发条件太窄（明示条件里道歉很可能被标成“条件”而不是“红线”），同时太宽（付款方“我不道歉、钱照给”会被反向误连）。
- **conservative**：`confirm_question`、`evidence_hash`、解绑词都是好东西，但四类信号全导向 `信息不足`，同人跨句和全组合在多争点案子里几乎必触发；pair signal 没有方向，硬的一边也会被降，理由还会写反；条件词正则误报（“只要求”“他的话”“不要是”）。
- **graph**：`independent_status` 的思路是对的，但 `LinkDraft` 让模型直接判断“谁是谁的前提”，等于自己破了“模型只抽取、代码算关系”的原则；七道闸门只校验自洽，不校验真假；改 `status` 语义会破坏旧快照和评分表；一天做不完，Tarjan、BFS、Java DTO、6 条回归都不是一天的活。

三个共同的根问题，反方说对了：**共现不是条件；四态里没有“争点本身没问题、但独立性未确认”这一档；改金标准等于改考卷。** 我的方案逐条处理：共现只报“疑似”，不改状态；不加第五态，加正交维度；`expected` 一行不改，只加 `expected_coupling`。

---

## 二、具体怎么落地

### 1. `ai/app/schema.py`：新增字段，全部有默认值

```python
CouplingKind = Literal["明示", "疑似"]
CouplingResolution = Literal["independent", "dependent"]
HeadlineKind = Literal["无争点", "各争点都有解", "部分有解",
                       "需引入新变量", "信息不足",
                       "存在未确认绑定", "已确认绑定"]

class Coupling(BaseModel):
    signal_id: str          # sha1(case_id|party|blocker|dependent|evidence_hash)[:12]
    blocker: str            # 硬的一边，如 "apology"
    dependent: str          # 软的一边，如 "money"
    party: str              # 谁表达了这层可能绑定
    kind: CouplingKind      # 同句有明确条件词=明示；只有硬+软共现=疑似
    evidence: str           # 整句原话，逐字
    evidence_hash: str      # sha1(norm(evidence))[:12]
    source_index: int       # 第几条 utterance
    resolution: Optional[CouplingResolution] = None

class IssueStatus(BaseModel):
    ...  # 原字段全部不动
    coupled_with: list[str] = Field(default_factory=list)
    coupling_kind: Optional[CouplingKind] = None
    coupling_ids: list[str] = Field(default_factory=list)
    coupling_note: Optional[str] = None
    confirm_question: Optional[str] = None

class CaseAssessment(BaseModel):
    ...  # issues/headline 不动
    headline_kind: HeadlineKind = "无争点"
    couplings: list[Coupling] = Field(default_factory=list)
    has_unconfirmed_coupling: bool = False

class CaseContext(BaseModel):
    ...  # 原字段全部不动
    coupling_resolutions: dict[str, CouplingResolution] = Field(default_factory=dict)

class Analysis(BaseModel):
    ...  # 原字段全部不动
    raw_text: str = Field(default="", exclude=True)  # analyse() 写入，不进 Java JSON
```

关键点：`IssueStatus.status` **不加任何新值**，`_judge_issue` 不改。`coupled_with` 是提示，不是状态。

### 2. 新模块 `ai/app/coupling.py`：检测与标注

```python
HARD = ("绝不", "坚决不", "不可能", "没得谈", "免谈", "休想", "想都别想",
        "不会同意", "绝不同意", "不同意", "不能接受", "必须做到",
        "一定要", "一分不能少", "没商量", "不接受")
SOFT_RE = re.compile(r"好说|没问题|可以给|能给|愿意给|可以谈|没意见|我认|"
                     r"好商量|不是问题|无所谓|随你|看着办|我不在乎|(?<!不)可以(?!不)")
UNBIND_RE = re.compile(r"一码归一码|两码事|分开算|各算各的|各归各|不搭界|"
                       r"扯不到一起|跟.{0,8}没关系|和.{0,8}没关系|与.{0,8}没关系")
COND_RE = re.compile(r"如果|只要(?!\s*[0-9零一二两三四五六七八九十百千万])|"
                     r"除非|前提|要是|若是|的话|"
                     r"先(?=.{0,8}(再|才|道歉|赔|给|拆|履行|解决))")

def _hard(ref):
    q = ref.quote
    h = any(w in q for w in HARD)
    s = bool(SOFT_RE.search(q))
    if h and not s:
        return True
    if s and not h:
        return False
    return ref.negotiability in ("红线", "条件")

def _soft(ref):
    q = ref.quote
    h = any(w in q for w in HARD)
    s = bool(SOFT_RE.search(q)) or bool(money_numbers(q))
    if h and not s:
        return False
    if s and not h:
        return True
    return ref.negotiability in ("开价", "已让步")

def _demands(ref):
    # 关键方向判据：blocker 必须是说话人自己在“要”的东西；
    # 付款方说“我不道歉、钱照给”时 apology.stance=不要，直接不连。
    return ref.stance == "要" or any(w in ref.quote for w in ("必须", "要求", "一定要"))

def _explicit(raw, qa, qb):
    na, nb = norm(qa), norm(qb)
    if not na or not nb or na not in norm(raw) or nb not in norm(raw):
        return False
    for sent in re.split(r"[。！？；]", raw):
        ns = norm(sent)
        if na in ns and nb in ns and COND_RE.search(sent):
            return True
    return False

def detect(utterances, ctx):
    out = []
    for idx, (party, a) in enumerate(utterances):
        raw = a.raw_text or "".join(r.quote for r in a.issues)
        if UNBIND_RE.search(raw):
            continue  # 明确解绑，整句不连
        by = {}
        for r in a.issues:
            by.setdefault(r.issue_code, []).append(r)
        hard, soft = {}, {}
        for code, refs in by.items():
            h = any(_hard(r) for r in refs)
            s = any(_soft(r) for r in refs)
            if h and not s:
                hard[code] = refs
            elif s and not h:
                soft[code] = refs
            # 同一争点又硬又软 = 引用截断/歧义，不参与，避免乱连
        for dep, dep_refs in soft.items():
            for blk, blk_refs in hard.items():
                if dep == blk:
                    continue
                if not any(_demands(r) for r in blk_refs):
                    continue
                qd = next(r.quote for r in dep_refs if _soft(r))
                qb = next(r.quote for r in blk_refs if _hard(r))
                kind = "明示" if _explicit(raw, qd, qb) else "疑似"
                eh = hashlib.sha1(norm(raw).encode("utf-8")).hexdigest()[:12]
                sid = hashlib.sha1(
                    f"{ctx.case_id}|{party}|{blk}|{dep}|{eh}".encode("utf-8")
                ).hexdigest()[:12]
                out.append(Coupling(
                    signal_id=sid, blocker=blk, dependent=dep, party=party,
                    kind=kind, evidence=raw, evidence_hash=eh, source_index=idx,
                ))
    return out
```

### 3. `ai/app/assess.py`：接入，但不改状态

```python
def assess(utterances, ctx):
    ...  # 原来的 issues 计算一行不动
    couplings = apply_couplings(issues, detect(utterances, ctx), ctx)
    headline, kind = _headline(issues, couplings)
    return CaseAssessment(
        issues=issues,
        couplings=couplings,
        has_unconfirmed_coupling=any(c.resolution is None for c in couplings),
        headline=headline,
        headline_kind=kind,
    )
```

`apply_couplings` 只做三件事：

1. `ctx.coupling_resolutions[signal_id] == "independent"` → 丢弃这条边，不显示；
2. 否则把 `blocker` 写进 `dependent_issue.coupled_with`，写 `coupling_ids`、`coupling_kind`、`coupling_note`；
3. 生成 `confirm_question`，例如：

```text
「金额/补偿」和「道歉/尊重」是不是绑在一起的？
如果「道歉/尊重」谈不成，「金额/补偿」还按现在说的算吗？
```

`coupling_note` 的措辞必须只描述可观察事实，不写动机：

- 疑似：`表面有解；但孙某在同一句话里对「道歉/尊重」划红线、对「金额/补偿」给可谈姿态，疑似绑定，未确认前不能当作可单独成交`
- 明示：`原话明示以「道歉/尊重」为条件；未确认是真实底线还是口头策略`
- 已确认 dependent：`已由调解员确认以「道歉/尊重」为前提；该前提原则性对立，本争点实际也谈不成`

`_headline` 增加一条硬规则：

```python
by = {i.issue_code: i for i in issues}
risky = [c for c in couplings
         if c.dependent in by and by[c.dependent].status == "有解"]
if risky:
    # 只要有一个“有解”争点被绑定，标题绝不能再裸着写
    # “各争点都有解”或“部分有解”
    if any(c.resolution == "dependent"
           and c.blocker in by and by[c.blocker].status == "原则性对立"
           for c in risky):
        head = "已确认绑定，相关争点实际也谈不成 —— " + detail
        kind = "已确认绑定"
    else:
        head = ("注意：存在未确认的争点绑定，部分『有解』可能不成立 —— "
                + detail + "；先确认：" + questions)
        kind = "存在未确认绑定"
else:
    ...  # 原来的四态聚合
```

这一步专门修反方指出的“minimal 案级标题仍显示部分有解”的问题。案子 5 以后不会只显示“部分有解 —— 道歉：原则性对立；金额：有解”，而会显示“存在未确认绑定，部分『有解』可能不成立”。

### 4. `ai/app/translate.py`：一行

```python
analysis.raw_text = said
```

模型 schema 不变，不新增调用，不新增 `LinkDraft`。

### 5. `ai/app/validate.py`：补三个真问题

1. **`IssueRef.quote` 现在根本没走逐字校验**（`validate.py` 第 679-687 行只查 hypotheses/surface_demand/contrary）。新增：

```python
def check_issue_quote_verbatim(analysis, source):
    findings = []
    for i, ref in enumerate(analysis.issues):
        r = verbatim_ratio(ref.quote, source)
        if r >= VERBATIM_THRESHOLD:
            continue
        findings.append(Finding(
            code="issue_quote_not_verbatim",
            severity="high" if r < 0.5 else "medium",
            field=f"issues[{i}].quote",
            message=f"争点引文与原文只重合 {r:.0%}，不是逐字引用",
            evidence=ref.quote[:80],
        ))
    return findings
```

耦合证据一律用 `raw_text` 整句，不用模型 quote；quote 只用于定位两个争点。找不到 quote 就降为“疑似”，不会把编造的 quote 当证据。

2. **`_HARD_REFUSAL` 不含“必须做到”**。补：`"不同意", "不能接受", "必须做到", "一定要", "一分不能少", "没商量", "不接受"`。孙某那句“这个必须做到”不再依赖模型把它标成红线。

3. **`check_issue_coverage` 只查 money**。扩展到 apology/structure/process/relocation/daylight，漏标报 `issue_missing`（medium）。这不是为了硬造争点，而是让“模型漏标道歉”失败时**响一声**，而不是静默地没有耦合。

### 6. `ai/app/render.py`：把提示放在状态同一行

```python
suffix = f"（{i.coupling_note}）" if i.coupling_note else ""
lines.append(f"- **{i.label}**：{i.status}{suffix}")
if i.confirm_question:
    lines.append(f"  - 先问一句：{i.confirm_question}")
```

如果 UI 只显示四个字的状态，这次修复等于没做。

### 7. Java 契约（现在还没有 Java，先定死）

- `POST /assess` 每次传**全量** `utterances[{id, party, text}]` + `revision` + `coupling_resolutions{signal_id: "independent"|"dependent"}`；
- Python 无状态、全量重算；旧 assessment 只做历史快照；
- `signal_id` 含 `evidence_hash`：改了原话或新增发言，旧确认自动失效，必须重新确认；
- 不建新表，评估快照存 JSON；
- UI 必须同时显示 `status`、`coupling_note`、`confirm_question`，不能只读 status。

---

## 三、反方提出的问题：哪些必须处理，怎么处理

| 反方问题 | 处理 |
|---|---|
| 共现不是条件，三个方案都把推测编码成规则 | 接受。共现只产生“疑似”，**不改 status**；只有同句条件词才“明示”，且仍标“未确认”。输出写“疑似/待确认”，不写“已绑定”。 |
| 改金标准等于改考卷，7/7 作废 | 接受。`gold_cases.json` 的 `expected` 一行不改；E 只加 `expected_coupling`。7/7 仍然是回归闸门。 |
| 付款方反向误连：“我不道歉、钱照给” | 必须处理。blocker 必须 `stance=="要"`（说话人在要求对方）；赵某道歉 stance=不要，不连。新增负例 F。 |
| conservative 的“信息不足”会刷屏 | 不采用它的降级，只保留 `confirm_question`、`evidence_hash`、解绑词；同人跨句和全组合规则不进入 v1。 |
| minimal 案级标题仍“部分有解” | 必须处理。`_headline` 加“存在未确认绑定”分支，有“有解”争点被绑定时绝不裸写“各争点都有解/部分有解”。 |
| `IssueRef.quote` 没走逐字校验 | 必须处理。新增 `check_issue_quote_verbatim`；耦合证据用整句 `raw_text`，quote 只定位，找不到就降“疑似”。 |
| `_HARD_REFUSAL` 不含“必须做到” | 必须处理。补词表，孙某那句不再依赖模型标签。 |
| 影子边兜不住“模型漏标孙某红线” | 部分处理。扩展 `check_issue_coverage` 到 apology/structure，漏标报 `issue_missing`，失败要响；但不让代码凭关键词硬造争点。残余风险写进限制。 |
| “一码归一码”解不掉 | 必须处理。`UNBIND_RE` 覆盖“一码归一码/两码事/分开算/各算各的/跟…没关系”，同句出现即不连。跨句解绑列为残余风险。 |
| 跨话轮/跨句条件漏判 | v1 不修，明确标为限制。只做同一次 `Analysis`；不允许全案“硬+软”乱连。下一步优先让 Java 把相邻两句拼成一条 utterance，而不是让模型判依赖。 |
| graph 让模型判依赖 | 拒绝。不加 `LinkDraft`/`condition_on`/`depends_on`；模型只填 issue_code/stance/negotiability/quote。 |
| graph 的 `independent_status` | 吸收思想，不吸收字段。`status` 永不覆盖，天然就是 independent；将来要传播再加 `effective_status`，不改四态。 |
| 静态快照 / 口头策略 vs 真实底线 | 保留 `SNAPSHOT_NOTE`；所有耦合默认“未确认”；`coupling_resolutions` 由人工确认；`signal_id` 含 `evidence_hash`，新证据自动要求重确认。 |
| 法律强制约束（消防通道/违建） | **本次不做，且不能假装做了。** 单独下一条规则：`CaseContext.non_negotiable` + `_judge_issue` 强制“原则性对立”，并加“一方软了仍判原则性对立”的测试。这条上线前，涉消防/违建的案子不能只信耦合层。 |
| Java 只传增量 | 契约要求全量 utterances + revision；Python 校验 `utterance_count`，不匹配返回错误，不猜。Java 未建，先作为接口约定。 |

---

## 四、怎么验证改对了

### 现有 5 个金标准案子（状态预期一行不改）

| 案子 | 原 expected | 新增断言 |
|---|---|---|
| A | money=有解 | `couplings == {}` |
| B | money=需引入新变量 | `couplings == {}` |
| C | structure=原则性对立 | `couplings == {}` |
| D | money=信息不足, process=信息不足 | `couplings == {}` |
| E | apology=原则性对立, money=有解 | `money.coupled_with == ["apology"]`, `coupling_kind == "疑似"`, `headline_kind == "存在未确认绑定"`, headline 含“未确认” |

**E 的 `expected` 仍然是 money=有解。** 如果实现后 money 变成“信息不足”或“需引入新变量”，测试直接失败——这是防止“改考卷”的闸门。

### 新增 2 个端到端金标准案子

**F_payer_refuses（反向 + 跨话轮负例）**

- 孙某：「赔偿两千就行，这个好说。」（单独一条）
- 孙某：「道歉必须做到。」（单独一条）
- 赵某：「道歉？不可能。赔偿两千我可以给。」
- 预期：apology=原则性对立，money=有解，`couplings == {}`。
- 作用：证明付款方拒绝道歉不会被当成“钱以道歉为前提”；也证明跨话轮不会全案连坐。

**G_explicit_condition（明示条件正例）**

- 孙某：「赔偿两千可以，但他必须先当面道歉。」
- 赵某：「道歉？不可能。赔偿两千我可以给。」
- 预期：apology=原则性对立，money=有解，`money.coupled_with == ["apology"]`，`coupling_kind == "明示"`。
- 作用：证明“同句条件词 + 方向正确”能被识别为明示，且仍然不改状态。

### 新增确定性单测 `ai/tests/test_coupling.py`（不调模型）

1. `test_e_suspected_coupling_keeps_status`：E 的状态不变，只多出疑似绑定。
2. `test_payer_reverse_not_coupled`：赵某“道歉不可能、钱可以给”不产生边。
3. `test_explicit_condition_marks_明示`：“赔偿可以，但必须先道歉”产生明示边。
4. `test_unbind_phrase`：“一码归一码/跟道歉没关系”不产生边。
5. `test_cross_turn_not_coupled`：道歉和钱分两条 utterance，不产生边。
6. `test_headline_with_third_solvable_issue`：E 再加一个 process=有解，标题仍必须含“未确认”，不能裸写“部分有解”。
7. `test_confirmed_independent_suppresses`：`coupling_resolutions` 传 `independent`，警告消失。
8. `test_confirmed_dependent_strengthens`：传 `dependent`，标题变“已确认绑定，相关争点实际也谈不成”，但 money 的 status 仍是“有解”（两层分别表达）。
9. `test_issue_quote_not_verbatim`：编造的 `IssueRef.quote` 被报 high。
10. `test_issue_coverage_apology`：原话说“道歉”但没标 apology，报 `issue_missing`。

### 可证伪的判据

- 如果 E 的标题还是裸的“部分有解 —— 道歉：原则性对立；金额：有解” → 修复失败。
- 如果 E 的 money 不是“有解” → 改了考卷，7/7 测试失败，回退。
- 如果 F 出现任何 coupling → 过度连边，失败。
- 如果 G 的 `coupling_kind != "明示"` → 条件识别太弱，失败。
- 如果第 4 条“一码归一码”仍产生 coupling → 解绑没接住，失败。
- 如果第 6 条标题出现“各争点都有解”或裸“部分有解” → 案级标题泄漏，失败。

---

## 五、一句话结论

**选 minimal 的工程骨架，但把“降级”换成“独立提示层”：四态不动、7/7 不作废，捆绑只报疑似并给一句确认问题，人工确认后才说“实际谈不成”——这是三个方案里唯一既不撒谎、又能一天落地的做法。**

---

# 反方意见

## 先给四个直接回答

1. **最容易继续给「有解」：minimal。** 它的触发条件最窄，漏掉的恰好是最明确的捆绑形式。
2. **最容易让「信息不足」泛滥：conservative。** 四类信号全导向信息不足，其中「同人跨句」和「全组合」两条在多争点案子里几乎必触发。
3. **模型字段最容易被糊弄：graph。** `LinkDraft` 让模型直接判断「谁是谁的前提」，七道闸门只校验自洽，不校验真假。
4. **三个都会在常见情况下直接算错。** 最典型：minimal 和 conservative 都会把付款方的「我不道歉、钱照给」误判成「钱以道歉为前提」；conservative 的 `只要求/他的话` 会误触发条件；graph 的「先赔钱我再道歉」会因为钱被标成开价而丢边。

---

## minimal：最乐观，而且乐观在案级标题上

**触发条件太窄。** 规则要求同一个 `Analysis` 里 A 的 `negotiability == 红线`。但最明确的捆绑是「赔偿可以，但他必须先道歉」——这里道歉很可能被标成「条件」而不是「红线」，`red` 为空，规则根本不触发，金额仍有解。方案自己承认要加 `condition_on`，但那已经超出「半天」的范围。**最该拦的明示条件，恰好不在最小方案的覆盖里。**

**跨话轮直接失效。** A 的「道歉必须」和 B 的「钱好说」不在同一次 `analyse` 就不触发。方案把「上游必须按一整轮发言调用」写成前提，但这只是把失败推给了调用方；真实系统里按句切分很常见，一拆就静默漏判。

**完全不看 `ctx.payer/receiver`。** 赵某（付方）说「道歉不可能，赔偿两千可以给」，孙某（收方）只说「赔两千就行」——付款方拒绝道歉、同时愿意付钱，这不是「收款方的钱以道歉为前提」。但 minimal 照样会从赵某的同一句话建边，把 money 从有解降成需引入新变量。`ctx` 里明明有角色表，规则没用。这个反向误连比案子 5 更常见。

**案级标题没有真正修。** minimal 只是用降级后的 issues 重跑 `_headline`（`D:/agent-project/jieling-shapan/ai/app/assess.py` 第 171-178 行）。只要案子里还有第三个争点是「有解」，标题仍然是「部分有解」。调解员还是带着「还能谈」的预期上场——这正是原 bug 的形态。案子 5 只有两个争点，测试覆盖不到这个情况。

**「现有逐字校验」是假的。** `IssueRef.quote` 根本没有走 `check_evidence_verbatim`；`D:/agent-project/jieling-shapan/ai/app/validate.py` 第 679-687 行只查了 hypotheses / surface_demand / contrary。`check_negotiability_consistency` 是 medium（第 468、477 行），`has_blocking` 只认 high（第 727-728 行），`run_cases.py` 第 52-56 行也是只要 `analysis is not None` 就收，不看 `r.ok`。模型把「不可能」标成「情绪表达」，规则就永远不触发，没有任何东西会拦住它。

---

## graph：把「模型不判依赖」这条原则自己破了

**`LinkDraft` 就是模型在判依赖。** `dependent_issue / required_issues / logic / relation / explicit` 全是语义判断，不是抽取。七道闸门检查的是「这条 link 和模型自己标的其他字段是否自洽」，不是「这条 link 是否真实」。一个自洽但错误的 link 可以全部通过。

**`confidence` 被明确排除在传播之外。** 低置信的编造边照样降级。模型没法用置信度保护自己，代码也不给它这个机会。这是为了「宁可悲观」做的取舍，但代价是模型 hallucinate 一条边就能改状态。

**`logic` 和 `explicit` 可被模型用来放宽闸门。** 原话是「A 且 B」，模型写 `any_of`，一个前提满足就放行；代码没有检查原话里是「或者」还是「并且」。`explicit=true` 会把 required 的 stance 检查放宽，只要 quote 里出现一个条件词即可，而这个条件词完全可以和两个争点无关（比如「如果你不赔我就告你」）。

**影子边兜不住案子 5 的关键失败。** gate 7 的 hard 判定是「红线或 `_HARD_REFUSAL`」。`_HARD_REFUSAL` 不包含「必须做到」。如果模型没有把孙某的道歉标成红线，影子扫描在孙某这句话里找不到 hard；赵某那句「不可能」虽然是 hard，但他的道歉 stance 是「不要」，而影子边要求 required stance=「要」——所以也生成不了。**方案说「模型漏抽时靠它兜住案子 5」，但在「模型漏标孙某红线」这个最可能的失败模式下，影子边恰好不触发。** 它只能兜住「模型标了红线但忘了写 link」，兜不住「模型没标红线」。

**「先赔钱，我再道歉」会丢边。** gate 3 要求 required 必须是红线/条件；这里钱很可能被标成开价，link 直接被丢，道歉可能仍有解或信息不足。以付款为前置条件的捆绑在调解里非常常见，这个 gate 的假设「前提一定是硬拒绝」不成立。

**环内全有解时保持有解。** 「你签我才付、你付我才签」这种先后顺序问题，系统会说「有解」。方案自己承认「若现实里谁先动是真障碍，会偏乐观」，但状态词还是「有解」，调解员读到的就是有解。

**改 `status` 的语义是破坏性变更。** 现在 `IssueStatus.status` 是独立判断，评分表的四个词、旧 7/7、`_headline`、Java 快照全都按这个语义。graph 把它改成「传播后的有效状态」，字段名不变。旧快照和新快照不能直接比，评分表的口径也变了。加 `independent_status` 缓解不了这个语义迁移问题。

**一天做不完。** 七道闸门、Tarjan SCC、BFS 路径、Java DTO、6 条回归、prompt、UI 双列，还要调真实语料。这不是一天的活。

---

## conservative：信息不足会淹没调解员，而且误报点很具体

**四类信号全导向「信息不足」。** 争点内条件词、同句红线+让价、原话有条件词且争点≥2 的全组合、同一个人跨句硬+软。最后一条尤其宽：当事人在不同时间对 A 硬、对 B 软，哪怕两件事毫无关系，B 也会被降成「信息不足（条件未确认）」。多争点调解里这是常态。**评分表对「信息不足」的定义是「有一方压根没表态」，这里双方都说过话**——调解员会按旧定义理解成系统丢了发言。

**pair signal 没有方向。** `issue_codes=[h, s]`，gate 里 `st.issue_code in s.issue_codes` 就算命中，硬的一边和软的一边都会被降级。硬的一边的 reason 会写成「它被软的一边锁住」，方向正好反了。比如「钱一分不能少，道歉可以谈」，如果 money 因金额重叠判了有解，这个 signal 会把 money 也降成信息不足，并说 money 被 apology 锁住——实际上是反的。

**条件词正则会误报。** `只要(?!数字)` 挡不住「只要求」（only demand）；「的话」会命中「他的话/这样的话」；「要是」会命中「不要是」。这些在中文口语里都很常见，一命中就把本来有解的争点打成信息不足。

**事实性条件也会被降级。** 「如果是我家漏的，我赔」——对方已经认了「是我家漏的」，条件已满足，但代码不查跨方，只要 money 的 quote 里有「如果」就降成信息不足。这是调解里最常见的责任表述之一。

**「硬拒绝不靠模型标签」只对了一半。** 它扫的是 `r.quote`，而 quote 是模型选的。模型把 quote 截成「道歉」，词表就扫不到；模型把整段都塞进 quote，hard 和 soft 同时命中，`h != s` 又会把这条 signal 排除。`IssueRef.quote` 本身没有逐字校验，所以这个防线比方案说的弱得多。

**「一码归一码」解不掉。** 方案明确说模型无权把「信息不足」改回「有解」，只能靠 Java 人工确认。当事人已经明说「钱和道歉没关系，一码归一码」，系统仍然显示信息不足，直到调解员去点一下。graph 的 gate 5 列了「归…归/分开/各算各的/没关系/不影响」，但「一码归一码」只有一个「归」，也匹配不上。**三个方案都接不住这句最常见的解绑话。**

**确认 dependent 之后的状态机没写清。** `resolved` 只给 `independent` 置 True，`dependent` 仍是未确认；step 4 写在循环外，用了一个没定义的 `resolution`，还依赖 step 3 才填的 `st.blocked_by`。按伪代码直接实现，确认 dependent 之后很可能仍显示「条件未确认」，只有前提已经是原则性对立时才升级。这是一个需要补状态（未确认/确认独立/确认依赖）的半成品。

---

## 三个共同的根问题

**1. 共现不是条件。** 案子 5 的原话里没有「如果/前提/只要」。孙某说的是「道歉必须做到，赔偿只要两千好说」——这是两个并列诉求，不是「钱以道歉为前提」。调解员的「很可能」是一个关于现实行为的先验，不是文本里的事实。三个方案都把这个先验编码成了代码规则：案子 5 会「对」，但大量「A 硬 B 软但两件事独立」的案子会被误降。这正好撞上调解员自己在 Q3 里说的第 2 条——**「容易脑补附加动机，把推测当成事实」**。系统只是把脑补从模型挪进了 Python，确定性并不等于真实性。

**2. 四态词表里没有「争点本身没问题、但独立性未确认」这一档。** minimal/graph 把它塞进「需引入新变量」（定义是「补上就行」），conservative 塞进「信息不足」（定义是「有一方没表态」）。两个都是在让调解员按旧定义误读。`gap_kind`、`independent_status`、`reason` 写再多，第一眼看到的还是那个四字状态。加第五态会破坏评分表口径，所以三个方案都不敢加——但不敢加不等于塞进旧词就对了。

**3. 改金标准等于改考卷。** `D:/agent-project/jieling-shapan/ai/cases/gold_cases.json` 的注释说 expected 是从案情事实手推的。把 E 的 money 从「有解」改成「需引入新变量/信息不足」，改的是调解员关于现实行为的先验，不是案情事实。更关键的是：调解员 Q1 刚勾了「7 条全同意」（其中就包括案子 5 金额有解），Q3 又说实际上钱谈不成。这两个回答是矛盾的。三个方案都直接改 E 的预期并同步评分表，等于把「7/7」这个验证结果作废了，却没有重新访谈。graph 至少保留了 `expected_independent.money=有解`，minimal/conservative 是直接覆盖，更糟。

---

## 如果一定要选

**minimal 是唯一勉强能在一天内落地、且不引入模型对依赖关系判断的方案**，但它现在这版不能上。至少要先修三件事：用 `ctx.payer/receiver` 挡掉付款方的反向误连；识别「一码归一码/没关系/各算各的」直接解绑；不要把耦合写进争点 `status`，改成案件级警告 + 一句确认问题。这样既不会把旧的 7/7 作废，也不会让调解员按「需引入新变量」误读。

**graph 是一天做不完的，而且它自己破了「模型只抽取、不判依赖」的原则。** 它的 `independent_status` 思路是对的，但 `LinkDraft` 的语义负担太重，`confidence` 又不参与判定，等于让模型大胆编、代码照单全收。

**conservative 的 `confirm_question` 是三个方案里最像调解动作的**，但它的「信息不足」会刷屏，条件词误报率只能靠真实访谈估；在 Java 侧还没建的情况下，它的 `coupling_resolutions` 人工确认闭环也无法验证。