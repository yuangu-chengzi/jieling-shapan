package com.jieling.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.jieling.client.PythonClient;
import com.jieling.client.PythonHttpException;
import com.jieling.domain.CaseEntity;
import com.jieling.domain.NegotiationEntity;
import com.jieling.domain.PlanEntity;
import com.jieling.dto.Dtos;
import com.jieling.repo.NegotiationRepo;
import com.jieling.repo.PlanRepo;
import com.jieling.web.Conflict;
import com.jieling.web.NotFound;
import org.springframework.dao.OptimisticLockingFailureException;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.locks.ReentrantLock;
import java.util.function.Consumer;

/**
 * 多轮对抗推演。
 *
 * <p>⚠️ 这里**一轮一轮跑**，不是一个请求跑完整场。
 * 因为调解员要在轮次之间改人设 —— 那是产品的一部分，不是可选项。
 *
 * <p>Java 持有全部状态；Python 无状态，每次把状态整个发过去、拿回下一轮。
 */
@Service
public class NegotiationService {

    private final NegotiationRepo repo;
    private final PlanRepo planRepo;
    private final CaseService caseService;
    private final PythonClient python;
    private final ObjectMapper mapper;

    /**
     * 同一场推演的写操作串行化：job 落库、同步 step / resume、自愈都要过它。
     *
     * <p>⚠️ 只在**同一个 JVM** 内有效。部署多台 Java 时，要靠 Redis 里的
     * 任务状态或数据库行锁 —— 当前是单实例，够用。
     *
     * <p>用 {@link ReentrantLock} 而不是 {@code synchronized}，是因为 {@code recover()}
     * 要 tryLock：自愈抢不到锁就跳过，**不能阻塞用户刷新页面**。
     */
    private final Map<String, ReentrantLock> jobLocks = new ConcurrentHashMap<>();

    private ReentrantLock lockFor(String negId) {
        return jobLocks.computeIfAbsent(negId, k -> new ReentrantLock());
    }

    public NegotiationService(NegotiationRepo repo, PlanRepo planRepo, CaseService caseService,
                              PythonClient python, ObjectMapper mapper) {
        this.repo = repo;
        this.planRepo = planRepo;
        this.caseService = caseService;
        this.python = python;
        this.mapper = mapper;
    }

    // ── 创建 ────────────────────────────────────────────────────────

    public Map<String, Object> create(String caseId, String planId,
                                      List<Dtos.Clause> plan, int maxRounds) {
        CaseEntity c = caseService.entity(caseId)
                .orElseThrow(() -> new NotFound("没有这个案子：" + caseId));

        // 人设从案子里的当事人初始化
        ObjectNode personas = caseService.personasOf(c);
        // ⚠️ 编排层目前只画了两方；三方要先泛化 speaker/audit 节点。
        //    在创建推演时就拒绝，别让它到「第一步」才由 Python 报 400。
        if (personas.size() != 2) {
            throw new IllegalArgumentException(
                    "对抗推演目前只支持两方当事人（这个案子有 " + personas.size() + " 方）");
        }

        String id = "n_" + UUID.randomUUID().toString().replace("-", "").substring(0, 10);
        String[] tag = planTag(caseId, planId, plan);
        NegotiationEntity e = new NegotiationEntity(id, caseId, maxRounds,
                caseService.writeJson(plan), tag[0], tag[1], personas.toString());
        repo.save(e);

        Map<String, Object> out = new LinkedHashMap<>(view(e));
        // 人设写得模糊时提醒一句 —— **只在开跑这一刻提醒**，别的时候是噪音。
        // 纯规则，不调模型；Python 那边挂了也不能挡住推演。
        try {
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("parties", personas);
            com.fasterxml.jackson.databind.JsonNode hints = python.personaCheck(payload);
            if (hints.has("hints") && hints.get("hints").isArray() && !hints.get("hints").isEmpty()) {
                out.put("persona_hints", hints.get("hints"));
            }
        } catch (Exception ex) {
            // 提醒是锦上添花，失败就静默跳过
        }
        return out;
    }

    /**
     * 算出「本场推演基于哪一版」，返回 {plan_id, plan_label}。
     *
     * <p>⚠️ 光看 plan_id 不够：调解员可能改了条款但**还没存版本**，
     * 那时候谈的既不是 v3 也不是 v4。所以要用条款内容再核一遍。
     * 这个判断只能在后端做 —— 前端算的话，换个客户端就对不上了。
     */
    private String[] planTag(String caseId, String planId, List<Dtos.Clause> plan) {
        if (planId == null || planId.isBlank()) {
            // 没传版本 = 谈的是一份还没存版本的草稿。
            // 可能是调解员手写的，也可能是 AI 起草后直接拿来试的 —— 不能只叫「手写方案」。
            return new String[]{null, "草稿（未存版本）"};
        }
        Optional<PlanEntity> found = planRepo.findById(planId)
                .filter(p -> caseId.equals(p.getCaseId()));
        if (found.isEmpty()) {
            // 版本被删了，但这场推演还在。不能装作什么都没发生。
            return new String[]{planId, "未知版本（原方案已删除）"};
        }
        PlanEntity p = found.get();
        String label = "v" + p.getVersion();
        if (!normalize(caseService.parse(p.getClausesJson()))
                .equals(normalize(caseService.parse(caseService.writeJson(plan))))) {
            label += "（含未保存修改）";
        }
        return new String[]{planId, label};
    }

    /** 只比「第几条 + 条款正文」，忽略字段顺序和格式差异。 */
    private List<String> normalize(JsonNode clauses) {
        List<String> out = new ArrayList<>();
        if (clauses == null || !clauses.isArray()) return out;
        for (JsonNode c : clauses) {
            out.add(c.path("clause_id").asText() + "\u0001" + c.path("text").asText().trim());
        }
        return out;
    }

    // ── 读 ──────────────────────────────────────────────────────────

    public Optional<Map<String, Object>> get(String negId) {
        return repo.findById(negId).map(e -> {
            // ⚠️ 先自愈再返回：上一次 step 的结果可能还在 Redis 里（Java 重启过）。
            //    幂等，靠 outbox 里的 turn_index 防重复。
            return view(recover(e));
        });
    }

    /**
     * 这个案子跑过的所有推演，新的在前。
     *
     * <p>⚠️ 连同**结论一起返回**（逐争点接受区间 / 还没解决的 / 下一步），
     * 不然「历次对比」要一场一场再拉一次，几场就是几个来回。
     * 场次本来就不多（一个案子的方案迭代次数），一次给全更划算。
     */
    public List<Map<String, Object>> listByCase(String caseId) {
        return repo.findByCaseIdOrderByCreatedAtDesc(caseId).stream()
                .map(e -> {
                    Map<String, Object> m = new LinkedHashMap<>();
                    m.put("neg_id", e.getNegId());
                    m.put("plan_id", e.getPlanId());
                    m.put("plan_label", e.getPlanLabel());
                    m.put("status", e.getStatus());
                    m.put("round_no", roundsOf(e));
                    m.put("max_rounds", e.getMaxRounds());
                    m.put("created_at", e.getCreatedAt());
                    m.put("has_recommendation", e.getRecommendationJson() != null);
                    // 分叉出来的场次：历史列表里要能看出「这是哪一支」
                    if (e.getParentNegId() != null) {
                        m.put("parent_neg_id", e.getParentNegId());
                        m.put("branch_label", e.getBranchLabel());
                        m.put("fork_at", e.getForkAt() == null ? 0 : e.getForkAt());
                    }
                    if (e.getRecommendationJson() != null) {
                        JsonNode rec = caseService.parse(e.getRecommendationJson());
                        m.put("zopa", rec.path("zopa"));
                        m.put("unresolved", rec.path("unresolved"));
                        m.put("next_move", rec.path("next_move").asText(""));
                    }
                    return m;
                }).toList();
    }

    private Map<String, Object> view(NegotiationEntity e) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("neg_id", e.getNegId());
        m.put("case_id", e.getCaseId());
        m.put("status", e.getStatus());
        m.put("max_rounds", e.getMaxRounds());
        m.put("plan_id", e.getPlanId());
        m.put("plan_label", e.getPlanLabel());
        m.put("plan", caseService.parse(e.getPlanJson()));
        m.put("personas", caseService.parse(e.getPersonasJson()));
        JsonNode turns = caseService.parse(e.getTurnsJson());
        m.put("turns", turns);
        m.put("round_no", roundsOf(e));
        // 一句一句话；前端据此知道「一轮要几个人各说一句」
        m.put("party_count", Math.max(1, caseService.parse(e.getPersonasJson()).size()));
        if (e.getRecommendationJson() != null) {
            m.put("recommendation", caseService.parse(e.getRecommendationJson()));
        }
        // 一句越界让步卡在这里，等调解员决定（P2）。刷新页面也要能看到。
        if (e.getPendingJson() != null && !e.getPendingJson().isBlank()) {
            m.put("pending", caseService.parse(e.getPendingJson()));
        }
        // 分叉出来的一场（P5）：界面据此显示「从第 N 句分出来」和这一支的标签
        if (e.getParentNegId() != null) {
            m.put("parent_neg_id", e.getParentNegId());
            m.put("fork_at", e.getForkAt() == null ? 0 : e.getForkAt());
            m.put("branch_label", e.getBranchLabel());
        }
        // 敏感度扫描（P6）：最近一次结果 + 正在跑的任务 id（刷新后接着轮询）
        if (e.getSensitivityJson() != null && !e.getSensitivityJson().isBlank()) {
            m.put("sensitivity", caseService.parse(e.getSensitivityJson()));
        }
        if (e.getSensitivityJobId() != null && !e.getSensitivityJobId().isBlank()) {
            m.put("sensitivity_job_id", e.getSensitivityJobId());
        }
        return m;
    }

    // ── 分叉实验（P5）────────────────────────────────────────────────

    /**
     * 从同一条对话历史分两支：前 `atTurn` 句完全一样，之后各改一个人设。
     *
     * <p>⚠️ 这**不是**两次独立跑 —— 两支的前半段是同一份 turns，
     * 所以比较的是「同一个过去下的两个未来」。
     */
    public Map<String, Object> fork(String negId, Dtos.ForkCreate req) {
        NegotiationEntity src = repo.findById(negId)
                .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
        requireTwoParties(src);
        JsonNode turnsNode = caseService.parse(src.getTurnsJson());
        if (!turnsNode.isArray()) {
            throw new IllegalArgumentException("这场推演的对话记录坏了");
        }
        ArrayNode turns = (ArrayNode) turnsNode;
        int at = req.atTurn();
        if (at < 1 || at > turns.size()) {
            throw new IllegalArgumentException("只能从已有对话里选一句来分叉（现在是第 1～" + turns.size() + " 句）");
        }
        ObjectNode personas = (ObjectNode) caseService.parse(src.getPersonasJson());
        int parties = Math.max(1, personas.size());
        int forkRound = at / parties;

        int maxRounds = req.maxRounds() == null
                ? Math.max(src.getMaxRounds(), forkRound + 1)
                : Math.max(forkRound + 1, Math.min(12, req.maxRounds()));

        List<Map<String, Object>> out = new ArrayList<>();
        for (Dtos.ForkVariant v : req.variants()) {
            if (!personas.has(v.role())) {
                throw new IllegalArgumentException("没有这个当事人：" + v.role());
            }
            ObjectNode p = personas.deepCopy();
            ObjectNode target = (ObjectNode) p.get(v.role());
            if (v.bottomLine() != null) target.put("bottom_line", v.bottomLine());
            if (v.position() != null) target.put("position", v.position());
            if (v.notes() != null) target.put("notes", v.notes());

            ArrayNode copied = mapper.createArrayNode();
            for (int i = 0; i < at; i++) {
                copied.add(turns.get(i));
            }

            String id = "n_" + UUID.randomUUID().toString().replace("-", "").substring(0, 10);
            NegotiationEntity child = new NegotiationEntity(
                    id, src.getCaseId(), maxRounds, src.getPlanJson(),
                    src.getPlanId(), src.getPlanLabel(), p.toString());
            child.setTurnsJson(copied.toString());
            child.setParentNegId(negId);
            child.setForkAt(at);
            child.setBranchLabel(v.label());
            repo.save(child);
            out.add(view(child));
        }
        Map<String, Object> res = new LinkedHashMap<>();
        res.put("source_neg_id", negId);
        res.put("forks", out);
        return res;
    }

    /** 这场推演分出来的两支（按创建顺序）。 */
    public List<Map<String, Object>> forks(String negId) {
        return repo.findByParentNegIdOrderByCreatedAtAsc(negId).stream()
                .map(this::view).toList();
    }

    /**
     * 进度广播（P4）：读 Python 暴露的 Redis 进度。
     *
     * <p>⚠️ 只读，不写业务表。前端用一个 `active` 判断要不要继续轮询；
     * 真正落库永远走 step / finish。
     */
    public Map<String, Object> progress(String negId) throws Exception {
        if (!repo.existsById(negId)) {
            throw new NotFound("没有这场推演：" + negId);
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> m = mapper.convertValue(
                python.negotiateProgress(negId), Map.class);
        return m;
    }

    // ── 任务队列（P4 完整版）────────────────────────────────────────

    /** 把「跑一句」丢进队列，立刻返回 job_id。 */
    public Map<String, Object> startStepJob(String negId) throws Exception {
        NegotiationEntity e = loadForStep(negId);
        JsonNode resp = python.startStepJob(statePayload(e));
        String jobId = resp.path("job_id").asText("");
        if (jobId.isBlank()) {
            throw new IllegalStateException("任务没有拿到 job_id");
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("job_id", jobId);
        return out;
    }

    /** 把「出推荐方案」丢进队列。 */
    public Map<String, Object> startFinishJob(String negId) throws Exception {
        NegotiationEntity e = repo.findById(negId)
                .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
        requireTwoParties(e);
        if (e.getPendingJson() != null && !e.getPendingJson().isBlank()) {
            throw new IllegalArgumentException("还有一句越界让步等你决定，先处理它");
        }
        if (caseService.parse(e.getTurnsJson()).isEmpty()) {
            throw new IllegalArgumentException("还没有任何对话，先跑几轮");
        }
        JsonNode resp = python.startFinalizeJob(statePayload(e));
        String jobId = resp.path("job_id").asText("");
        if (jobId.isBlank()) {
            throw new IllegalStateException("任务没有拿到 job_id");
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("job_id", jobId);
        return out;
    }

    /**
     * 任务状态。**done 时顺手把结果落库**（幂等），然后返回最新状态。
     *
     * <p>⚠️ 这是「读」带写：前端每 0.6 秒轮询一次，谁先看到 done 谁落库；
     * 靠 {@link #jobLocks} + `turn_index` 保证只落一次。
     *
     * <p>敏感度扫描（P6）的结果**不是**对话/推荐方案，单独落到 `sensitivityJson`，
     * 不经过 {@link #commitJob}。
     */
    public Map<String, Object> jobStatus(String jobId) throws Exception {
        JsonNode st;
        try {
            st = python.jobStatus(jobId);
        } catch (java.io.IOException ex) {
            // 任务 hash 过期（TTL 1 小时）之后 Python 返回 404。把登记的扫描任务
            // 清掉，别让界面一直显示「正在跑」；连不上 Python 就照常抛。
            if (ex instanceof PythonHttpException pe && pe.statusCode() == 404) {
                for (NegotiationEntity e : repo.findBySensitivityJobId(jobId)) {
                    e.setSensitivityJobId(null);
                    e.touch();
                    repo.save(e);
                }
                Map<String, Object> gone = new LinkedHashMap<>();
                gone.put("job_id", jobId);
                gone.put("status", "error");
                gone.put("message", "任务已经过期（Redis 只保留 1 小时），请重新开始");
                return gone;
            }
            throw ex;
        }
        String status = st.path("status").asText("");
        String negId = st.path("neg_id").asText("");
        String kind = st.path("kind").asText("");
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("job_id", jobId);
        out.put("status", status);
        out.put("kind", kind);
        if (st.has("progress")) {
            out.put("progress", st.get("progress"));
        }
        if (negId.isBlank()) {
            return out;
        }
        if ("done".equals(status)) {
            if ("sensitivity".equals(kind)) {
                JsonNode result = st.get("result");
                storeSensitivity(negId, jobId, result);
                if (result != null && !result.isNull()) {
                    out.put("result", result);
                }
            } else {
                commitJob(negId, st.path("result"));
            }
            get(negId).ifPresent(v -> out.put("negotiation", v));
        } else if ("interrupted".equals(status)) {
            storePending(negId, st.path("result"));
            get(negId).ifPresent(v -> out.put("negotiation", v));
        } else if ("error".equals(status)) {
            if ("sensitivity".equals(kind)) {
                clearSensitivityJob(negId, jobId);
            }
            out.put("message", st.path("message").asText("这一轮没产出结果"));
        }
        return out;
    }

    /**
     * 把 job 结果落库。幂等：只有 turns.size() == turn_index 才追加这一句。
     *
     * <p>冲突时重读重试一次：另一个实例可能刚好先提交；`turn_index` 复核
     * 保证重试不会重复追加。
     */
    private void commitJob(String negId, JsonNode result) {
        if (result == null || !result.isObject()) {
            return;
        }
        ReentrantLock lock = lockFor(negId);
        lock.lock();
        try {
            for (int attempt = 0; attempt < 2; attempt++) {
                try {
                    commitJobOnce(negId, result);
                    return;
                } catch (OptimisticLockingFailureException ex) {
                    if (attempt == 1) {
                        throw ex;
                    }
                }
            }
        } finally {
            lock.unlock();
        }
    }

    private void commitJobOnce(String negId, JsonNode result) {
        NegotiationEntity e = repo.findById(negId).orElse(null);
        if (e == null) {
            return;
        }
        String outboxId = result.path("outbox_id").asText("");
        if (result.has("turn_index")) {
            JsonNode turns = caseService.parse(e.getTurnsJson());
            int idx = result.path("turn_index").asInt(-1);
            JsonNode turn = result.get("turn");
            if (idx >= 0 && turns.size() == idx && turn != null && !turn.isNull()) {
                ((ArrayNode) turns).add(turn);
                e.setTurnsJson(turns.toString());
                e.touch();
                repo.save(e);
            }
            clearOutbox(negId, outboxId);
        } else if (result.has("recommendation")) {
            if (e.getRecommendationJson() == null) {
                e.setRecommendationJson(result.get("recommendation").toString());
                e.setStatus("done");
                e.touch();
                repo.save(e);
            }
            clearOutbox(negId, outboxId);
        }
    }

    // ── 敏感度扫描（P6）────────────────────────────────────────────

    /**
     * 把「换 N 条底线各跑一场」丢进队列，立刻返回 job_id。
     *
     * <p>⚠️ 扫描是**实验**：从这场推演的开头重跑前 2 轮（只改一条底线），
     * 每条各出一份推荐方案。它不改这一场的对话和推荐方案 ——
     * 结果单独存 `sensitivityJson`，刷新页面还能看。
     */
    public Map<String, Object> startSensitivity(String negId, Dtos.SensitivityCreate req)
            throws Exception {
        // 同一场的启动请求串行化：两个标签页同时点，也只会入一条扫描。
        // 用 jobLocks 而不是另起一把锁 —— 扫描登记也写同一行实体，
        // 必须和 step / resume / job 落库互斥。
        ReentrantLock lock = lockFor(negId);
        lock.lock();
        try {
            NegotiationEntity e = repo.findById(negId)
                    .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
            requireTwoParties(e);
            if (e.getPendingJson() != null && !e.getPendingJson().isBlank()) {
                throw new IllegalArgumentException("还有一句越界让步等你决定，先处理它");
            }
            JsonNode personas = caseService.parse(e.getPersonasJson());
            if (!personas.has(req.party())) {
                throw new IllegalArgumentException("没有这个当事人：" + req.party());
            }
            List<String> values = req.values().stream()
                    .map(v -> v == null ? "" : v.trim())
                    .filter(v -> !v.isEmpty())
                    .distinct()
                    .toList();
            if (values.size() < 2) {
                throw new IllegalArgumentException("至少要给两条**不同**的底线，否则没法比较");
            }
            int rounds = req.rounds() == null ? 2 : Math.max(1, Math.min(4, req.rounds()));

            // ⚠️ 幂等：这一场已经有扫描在排队 / 在跑，就把那个 job_id 直接还回去。
            //    重复点一次 = 双倍的模型调用，而扫描是最贵的一类任务。
            String existing = e.getSensitivityJobId();
            if (existing != null && !existing.isBlank()) {
                String status = "";
                try {
                    status = python.jobStatus(existing).path("status").asText("");
                } catch (Exception ex) {
                    if (!(ex instanceof PythonHttpException pe && pe.statusCode() == 404)) {
                        // Python 暂时不可用：不能确定旧扫描是不是还在跑，
                        // 宁可让用户等一下，也不能再开一条把模型调用翻倍
                        throw new IllegalStateException(
                                "上一场扫描的状态查不到（Python 暂时不可用），请稍后再试");
                    }
                    // 404 = 任务 hash 过期，清掉登记，按新扫描处理
                }
                if ("queued".equals(status) || "running".equals(status)) {
                    Map<String, Object> out = new LinkedHashMap<>();
                    out.put("job_id", existing);
                    out.put("reused", true);
                    return out;
                }
                // 任务已经结束：jobStatus 可能已经把结果落库、顺手清过登记。
                // ⚠️ 必须重读 —— 手里这份 e 是旧的，直接 save 会拿旧版本覆盖，
                //    加了 @Version 之后就是一次乐观锁冲突（实测）。
                e = repo.findById(negId)
                        .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
                if (e.getSensitivityJobId() != null && !e.getSensitivityJobId().isBlank()) {
                    e.setSensitivityJobId(null);
                    e.touch();
                    // ⚠️ 用返回值：merge 后新版本在返回的实例上，原对象还是旧版本。
                    //    不接住的话，下面再 save 会拿旧版本覆盖（@Version 下就是 409）。
                    e = repo.save(e);
                }
            }

            Map<String, Object> payload = statePayload(e);
            payload.put("party", req.party());
            payload.put("values", values);
            payload.put("rounds", rounds);
            JsonNode resp = python.startSensitivityJob(payload);
            String jobId = resp.path("job_id").asText("");
            if (jobId.isBlank()) {
                throw new IllegalStateException("扫描任务没有拿到 job_id");
            }
            e.setSensitivityJobId(jobId);
            e.touch();
            repo.save(e);

            Map<String, Object> out = new LinkedHashMap<>();
            out.put("job_id", jobId);
            out.put("party", req.party());
            out.put("values", resp.has("values") ? resp.get("values") : values);
            out.put("rounds", resp.path("rounds").asInt(rounds));
            return out;
        } finally {
            lock.unlock();
        }
    }

    /**
     * 扫描结果落库。**只有当前登记的那次扫描**能写 —— 连着开两次时，
     * 先跑完的旧任务不能覆盖新任务的结果。
     */
    private void storeSensitivity(String negId, String jobId, JsonNode result) {
        if (result == null || !result.isObject()) {
            return;
        }
        ReentrantLock lock = lockFor(negId);
        lock.lock();
        try {
            NegotiationEntity e = repo.findById(negId).orElse(null);
            if (e == null) {
                return;
            }
            String current = e.getSensitivityJobId();
            if (current != null && !current.isBlank() && !jobId.equals(current)) {
                return;
            }
            e.setSensitivityJson(result.toString());
            e.setSensitivityJobId(null);
            e.touch();
            repo.save(e);
        } finally {
            lock.unlock();
        }
    }

    /** 扫描失败：把登记的 job id 清掉，前端不用再轮询一个死任务。 */
    private void clearSensitivityJob(String negId, String jobId) {
        ReentrantLock lock = lockFor(negId);
        lock.lock();
        try {
            NegotiationEntity e = repo.findById(negId).orElse(null);
            if (e == null || e.getSensitivityJobId() == null) {
                return;
            }
            if (!jobId.equals(e.getSensitivityJobId())) {
                return;
            }
            e.setSensitivityJobId(null);
            e.touch();
            repo.save(e);
        } finally {
            lock.unlock();
        }
    }

    /** 任务停在越界让步上：把 pending 存起来（已经有一句在等就不覆盖）。 */
    private void storePending(String negId, JsonNode result) {
        if (result == null || !result.path("interrupted").asBoolean(false)) {
            return;
        }
        JsonNode pending = result.get("pending");
        if (pending == null || pending.isNull()) {
            return;
        }
        ReentrantLock lock = lockFor(negId);
        lock.lock();
        try {
            NegotiationEntity e = repo.findById(negId).orElse(null);
            if (e == null) {
                return;
            }
            if (e.getPendingJson() != null && !e.getPendingJson().isBlank()) {
                return;
            }
            e.setPendingJson(pending.toString());
            e.touch();
            repo.save(e);
        } finally {
            lock.unlock();
        }
    }

    // ── 结果 outbox 自愈（P4）──────────────────────────────────────

    /**
     * 上一次 step / finish 的结果可能已经算完、但没来得及落库（Java 重启了）。
     * Python 在返回前先把结果写进 Redis，这里在 GET 时顺手补进业务表。
     *
     * <p>⚠️ **幂等**：只有 `turns.size() == turn_index` 时才追加；
     * 已经落过就只清 outbox。读不到/连不上都静默跳过 —— 自愈不能拖垮 GET。
     */
    private NegotiationEntity recover(NegotiationEntity e) {
        ReentrantLock lock = lockFor(e.getNegId());
        // ⚠️ 自愈**不能阻塞 GET**：抢不到锁说明同一场正在写（step / job 落库 /
        //    另一个请求的自愈），跳过就行 —— 晚一次刷新再补，幂等。
        if (!lock.tryLock()) {
            return e;
        }
        try {
            for (int attempt = 0; attempt < 2; attempt++) {
                try {
                    NegotiationEntity cur = recoverOnce(e.getNegId());
                    return cur == null ? e : cur;
                } catch (OptimisticLockingFailureException ex) {
                    // 自愈失败不值得让 GET 报错：重读重试一次，再失败就下次再补
                    if (attempt == 1) {
                        return e;
                    }
                }
            }
            return e;
        } finally {
            lock.unlock();
        }
    }

    private NegotiationEntity recoverOnce(String negId) {
        // 锁内重读：外面传进来的实体可能已经旧了
        NegotiationEntity e = repo.findById(negId).orElse(null);
        if (e == null) {
            return null;
        }

        JsonNode ob;
        try {
            ob = python.negotiateOutbox(e.getNegId());
        } catch (Exception ex) {
            return e;
        }
        if (ob == null || !ob.path("active").asBoolean(false)) {
            return e;
        }
        String kind = ob.path("kind").asText("");
        String outboxId = ob.path("outbox_id").asText("");
        boolean changed = false;

        if ("step".equals(kind)) {
            JsonNode turns = caseService.parse(e.getTurnsJson());
            int idx = ob.path("turn_index").asInt(-1);
            JsonNode turn = ob.get("turn");
            if (idx >= 0 && turns.size() == idx && turn != null && !turn.isNull()) {
                ((ArrayNode) turns).add(turn);
                e.setTurnsJson(turns.toString());
                changed = true;
            }
        } else if ("finalize".equals(kind)) {
            JsonNode rec = ob.get("recommendation");
            if (e.getRecommendationJson() == null && rec != null && !rec.isNull()) {
                e.setRecommendationJson(rec.toString());
                e.setStatus("done");
                changed = true;
            }
        } else if ("pending".equals(kind)) {
            // 越界让步那一句：Java 连「有一句在等」都没收到时，把卡片拉回来
            JsonNode pending = ob.get("pending");
            JsonNode turns = caseService.parse(e.getTurnsJson());
            int idx = ob.path("turn_index").asInt(-1);
            boolean empty = e.getPendingJson() == null || e.getPendingJson().isBlank();
            if (empty && idx >= 0 && turns.size() == idx
                    && pending != null && !pending.isNull()) {
                e.setPendingJson(pending.toString());
                changed = true;
            }
        } else {
            return e;
        }

        // ⚠️ 先落库再清 outbox：save 撞乐观锁时 outbox 还在，重试才能补上
        if (changed) {
            e.touch();
            repo.save(e);
        }
        clearOutbox(e.getNegId(), outboxId);
        return e;
    }

    /** 结果已经落库，清掉 outbox。清不掉就留着，TTL 30 分钟自己会没。 */
    private void clearOutbox(String negId, String outboxId) {
        if (outboxId == null || outboxId.isBlank()) {
            return;
        }
        try {
            Map<String, Object> p = new LinkedHashMap<>();
            p.put("neg_id", negId);
            p.put("outbox_id", outboxId);
            python.clearOutbox(p);
        } catch (Exception ignored) {
            // 恢复逻辑是幂等的，下次 GET 再看一次就好
        }
    }

    /**
     * 已经说完的**轮**数。
     *
     * <p>⚠️ 一轮 = 每个当事人各说一句。turns 里存的是**句**不是轮，
     * 所以这里要除以人数。按句算的话，界面上会出现「双方都没说完就进下一轮」。
     */
    private int roundsOf(NegotiationEntity e) {
        int parties = Math.max(1, caseService.parse(e.getPersonasJson()).size());
        return caseService.parse(e.getTurnsJson()).size() / parties;
    }

    // ── 跑一轮 ──────────────────────────────────────────────────────

    public Map<String, Object> step(String negId) throws Exception {
        ReentrantLock lock = lockFor(negId);
        lock.lock();
        try {
            NegotiationEntity e = loadForStep(negId);
            int expected = caseService.parse(e.getTurnsJson()).size();

            Map<String, Object> state = statePayload(e);
            JsonNode resp = python.negotiateStep(state);

            // ⚠️ 模型调用期间别的请求可能改了这一场（另一个实例 / 另一个标签页）。
            //    锁只管本 JVM；这里再对着数据库复核一次，把覆盖变成 409。
            NegotiationEntity fresh = repo.findById(negId)
                    .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
            if (caseService.parse(fresh.getTurnsJson()).size() != expected
                    || (fresh.getPendingJson() != null && !fresh.getPendingJson().isBlank())) {
                throw new Conflict("这一轮期间有别的写入，请刷新再试");
            }
            e = fresh;

            // P2：这句话让出了底线里写明绝不让的东西，被拦下了。
            // ⚠️ 它**不落进 turnsJson** —— 调解员还没接受，就不是这场对话的一部分。
            if (resp.path("interrupted").asBoolean(false)) {
                e.setPendingJson(resp.get("pending").toString());
                e.touch();
                repo.save(e);
                Map<String, Object> out = new LinkedHashMap<>(view(e));
                JsonNode warns = resp.path("warnings");
                if (warns.isArray() && !warns.isEmpty()) {
                    out.put("warnings", warns);
                }
                return out;
            }

            JsonNode turn = resp.get("turn");
            if (turn != null && !turn.isNull()) {
                ArrayNode arr = (ArrayNode) caseService.parse(e.getTurnsJson());
                arr.add(turn);
                e.setTurnsJson(arr.toString());
                e.touch();
                repo.save(e);
                // 落库成功，outbox 可以清了（清不掉也没关系，恢复逻辑幂等）
                clearOutbox(e.getNegId(), resp.path("outbox_id").asText(""));
            }

            Map<String, Object> out = view(e);
            if (resp.hasNonNull("warning")) {
                out.put("warning", resp.get("warning").asText());
            }
            if (turn == null || turn.isNull()) {
                out.put("warning", resp.path("warning").asText("这一轮没产出结果"));
            }
            // 让步核对的结果（比如「与底线冲突」）要一起上去 —— 不能让分析层知道而调解员不知道
            JsonNode warns = resp.path("warnings");
            if (warns.isArray() && !warns.isEmpty()) {
                out.put("warnings", warns);
            }
            return out;
        } finally {
            lock.unlock();
        }
    }

    /**
     * 流式跑一轮：边生成边把「当事人正在说什么」推给前端。
     *
     * <p>⚠️ **判定的逻辑一行都没变** —— 格式校验、让步核对、底线冲突
     * 全在 Python 那边流结束之后做，这里推出去的 {@code delta} 只是
     * 「模型正在写什么」。真正的结果是最后那个 {@code turn}。
     *
     * <p>⚠️ Java 仍然是唯一写者：{@code turn} 到了才落库，中途断掉什么也不留。
     */
    public void stepStream(String negId, Consumer<Map<String, Object>> sink) throws Exception {
        NegotiationEntity e = loadForStep(negId);
        Map<String, Object> state = statePayload(e);

        JsonNode[] finalEvent = new JsonNode[1];
        String[] error = new String[1];

        python.streamNegotiateStep(state, ev -> {
            switch (ev.path("type").asText("")) {
                case "delta" -> sink.accept(Map.of(
                        "type", "delta", "speech", ev.path("speech").asText("")));
                case "turn" -> finalEvent[0] = ev;
                case "error" -> error[0] = ev.path("message").asText("这一轮没产出结果");
                default -> { /* 不认识的事件直接忽略，别让一次协议扩展把整场打断 */ }
            }
        });

        if (error[0] != null) {
            throw new IllegalStateException(error[0]);
        }

        JsonNode resp = finalEvent[0];

        // P2：越界让步 —— 这一句不落库，存成 pending 等调解员决定
        if (resp != null && resp.path("interrupted").asBoolean(false)) {
            e.setPendingJson(resp.get("pending").toString());
            e.touch();
            repo.save(e);
            Map<String, Object> out = new LinkedHashMap<>(view(e));
            out.put("type", "turn");
            JsonNode warns0 = resp.path("warnings");
            if (warns0.isArray() && !warns0.isEmpty()) {
                out.put("warnings", warns0);
            }
            sink.accept(out);
            return;
        }

        JsonNode turn = resp == null ? null : resp.get("turn");
        if (turn != null && !turn.isNull()) {
            ArrayNode arr = (ArrayNode) caseService.parse(e.getTurnsJson());
            arr.add(turn);
            e.setTurnsJson(arr.toString());
            e.touch();
            repo.save(e);
            clearOutbox(e.getNegId(), resp.path("outbox_id").asText(""));
        }

        Map<String, Object> out = new LinkedHashMap<>(view(e));
        out.put("type", "turn");
        JsonNode warns = resp == null ? null : resp.path("warnings");
        if (warns != null && warns.isArray() && !warns.isEmpty()) {
            // 让步核对的结果要一起上去 —— 不能让分析层知道而调解员不知道
            out.put("warnings", warns);
        }
        if (turn == null || turn.isNull()) {
            out.put("warning", resp == null ? "这一轮没产出结果"
                    : resp.path("warning").asText("这一轮没产出结果"));
        }
        sink.accept(out);
    }

    /**
     * 处理一句被拦下来的越界让步（P2）。
     *
     * @param decision accept = 接受风险（推荐方案永久带 ⚠️） / retry = 重跑这一句
     */
    public Map<String, Object> resume(String negId, String decision) throws Exception {
        if (!"accept".equals(decision) && !"retry".equals(decision)) {
            throw new IllegalArgumentException("decision 只能是 accept / retry");
        }
        ReentrantLock lock = lockFor(negId);
        lock.lock();
        try {
            NegotiationEntity e = repo.findById(negId)
                    .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
            requireTwoParties(e);
            if (e.getPendingJson() == null || e.getPendingJson().isBlank()) {
                throw new IllegalArgumentException("没有待处理的越界让步");
            }
            JsonNode pending = caseService.parse(e.getPendingJson());
            String token = pending.path("resume_token").asText("");
            int expected = caseService.parse(e.getTurnsJson()).size();

            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("resume_token", token);
            payload.put("decision", decision);
            payload.put("neg_id", negId);
            JsonNode resp = python.negotiateResume(payload);

            // 模型调用期间这一场可能又被写过（另一个实例 / 另一个标签页）。
            // 复核：对话不能变长，等的也必须还是同一张卡。
            NegotiationEntity fresh = repo.findById(negId)
                    .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
            if (caseService.parse(fresh.getTurnsJson()).size() != expected) {
                throw new Conflict("这一轮期间有别的写入，请刷新再试");
            }
            String freshToken = fresh.getPendingJson() == null || fresh.getPendingJson().isBlank()
                    ? ""
                    : caseService.parse(fresh.getPendingJson()).path("resume_token").asText("");
            if (!token.equals(freshToken)) {
                throw new Conflict("这张越界卡片已经处理过了，请刷新再试");
            }
            e = fresh;

            // 重跑出来的这一句又越界了 —— 换一张卡片，接着让调解员决定
            if (resp.path("interrupted").asBoolean(false)) {
                e.setPendingJson(resp.get("pending").toString());
                e.touch();
                repo.save(e);
                return view(e);
            }

            JsonNode turn = resp.get("turn");
            if (turn != null && !turn.isNull()) {
                ArrayNode arr = (ArrayNode) caseService.parse(e.getTurnsJson());
                arr.add(turn);
                e.setTurnsJson(arr.toString());
            }
            e.setPendingJson(null);
            e.touch();
            repo.save(e);
            clearOutbox(e.getNegId(), resp.path("outbox_id").asText(""));

            Map<String, Object> out = new LinkedHashMap<>(view(e));
            JsonNode warns = resp.path("warnings");
            if (warns.isArray() && !warns.isEmpty()) {
                out.put("warnings", warns);
            }
            return out;
        } finally {
            lock.unlock();
        }
    }

    /** 删一场推演记录。方案版本和助手会话都能删，这里也一样。 */
    @org.springframework.transaction.annotation.Transactional
    public boolean delete(String negId) {
        if (!repo.existsById(negId)) {
            return false;
        }
        repo.deleteById(negId);
        return true;
    }

    /** 编排层只支持两方 —— 在入口统一拦，别让 Python 到任务执行时才 400。 */
    private void requireTwoParties(NegotiationEntity e) {
        int n = caseService.parse(e.getPersonasJson()).size();
        if (n != 2) {
            throw new IllegalArgumentException(
                    "对抗推演目前只支持两方当事人（这场有 " + n + " 方）");
        }
    }

    private NegotiationEntity loadForStep(String negId) {
        NegotiationEntity e = repo.findById(negId)
                .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
        requireTwoParties(e);
        if (e.getPendingJson() != null && !e.getPendingJson().isBlank()) {
            throw new IllegalArgumentException("还有一句越界让步等你决定，先处理它");
        }
        if ("done".equals(e.getStatus())) {
            throw new IllegalArgumentException("这场推演已经结束了");
        }
        if (roundsOf(e) >= e.getMaxRounds()) {
            throw new IllegalArgumentException("已经到轮数上限，请点「出推荐方案」");
        }
        return e;
    }

    // ── 改人设 ──────────────────────────────────────────────────────

    public Map<String, Object> updatePersona(String negId, Dtos.PersonaPatch patch) {
        String role = patch.role();
        ReentrantLock lock = lockFor(negId);
        lock.lock();
        try {
            NegotiationEntity e = repo.findById(negId)
                    .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
            ObjectNode personas = (ObjectNode) caseService.parse(e.getPersonasJson());
            if (!personas.has(role)) {
                throw new IllegalArgumentException("没有这个当事人：" + role);
            }
            ObjectNode p = (ObjectNode) personas.get(role);
            if (patch.position() != null) p.put("position", patch.position());
            if (patch.bottomLine() != null) p.put("bottom_line", patch.bottomLine());
            if (patch.notes() != null) p.put("notes", patch.notes());
            if (patch.lifeSituation() != null) {
                p.set("life_situation", mapper.valueToTree(patch.lifeSituation()));
            }
            e.setPersonasJson(personas.toString());
            e.touch();
            repo.save(e);
            return view(e);
        } finally {
            lock.unlock();
        }
    }

    // ── 出推荐方案 ──────────────────────────────────────────────────

    public Map<String, Object> finish(String negId) throws Exception {
        ReentrantLock lock = lockFor(negId);
        lock.lock();
        try {
            NegotiationEntity e = repo.findById(negId)
                    .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
            requireTwoParties(e);
            if (e.getPendingJson() != null && !e.getPendingJson().isBlank()) {
                throw new IllegalArgumentException("还有一句越界让步等你决定，先处理它");
            }
            if (caseService.parse(e.getTurnsJson()).isEmpty()) {
                throw new IllegalArgumentException("还没有任何对话，先跑几轮");
            }
            int expected = caseService.parse(e.getTurnsJson()).size();
            JsonNode resp = python.negotiateFinalize(statePayload(e));

            // 分析师跑的时候对话可能又长了 / 另一个请求已经出了推荐方案
            NegotiationEntity fresh = repo.findById(negId)
                    .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
            if (caseService.parse(fresh.getTurnsJson()).size() != expected
                    || fresh.getRecommendationJson() != null) {
                throw new Conflict("这一轮期间有别的写入，请刷新再试");
            }
            e = fresh;

            e.setRecommendationJson(resp.get("recommendation").toString());
            e.setStatus("done");
            e.touch();
            repo.save(e);
            clearOutbox(e.getNegId(), resp.path("outbox_id").asText(""));
            return view(e);
        } finally {
            lock.unlock();
        }
    }

    // ── 基于推演结果调整方案 ────────────────────────────────────────

    /**
     * 看完这场推演，把方案往某个方向调一次，**直接存成一个新版本**。
     *
     * <p>为什么不让人再点一次「存为版本」：不存的话新方案就是个「手写方案」，
     * 「本次推演基于 v3」那条血缘就断了 —— 而那正是这个功能的重点。
     *
     * <p>不自动开新推演：调解员可能连调三次比一比，替他开三场是浪费。
     */
    public Map<String, Object> revise(String negId, String lean, String note,
                                      String base) throws Exception {
        NegotiationEntity e = repo.findById(negId)
                .orElseThrow(() -> new NotFound("没有这场推演：" + negId));
        if (caseService.parse(e.getTurnsJson()).isEmpty()) {
            throw new IllegalArgumentException("还没有任何对话，先跑几轮再调方案");
        }

        Map<String, Object> payload = statePayload(e);
        payload.put("lean", lean);
        payload.put("note", note == null ? "" : note);
        payload.put("base", base == null || base.isBlank() ? "plan" : base);
        if (e.getRecommendationJson() != null) {
            payload.put("recommendation", caseService.parse(e.getRecommendationJson()));
        }
        JsonNode resp = python.negotiateRevise(payload);

        List<Dtos.Clause> clauses = new ArrayList<>();
        for (JsonNode c : resp.path("clauses")) {
            clauses.add(new Dtos.Clause(c.path("clause_id").asText(), c.path("text").asText()));
        }
        if (clauses.isEmpty()) {
            throw new IllegalStateException("方案调整没有产出条款");
        }

        // 新版本的备注写明来源，版本列表里才看得出「这条是怎么来的」
        PlanEntity saved = caseService.createPlanEntity(e.getCaseId(), clauses,
                leanLabel(lean) + " · 由「" + e.getPlanLabel() + "」调整");

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("plan", caseService.planView(saved));
        out.put("changed", resp.path("changed"));
        out.put("why", resp.path("why").asText(""));
        out.put("deltas", resp.path("deltas"));
        JsonNode warns = resp.path("warnings");
        if (warns.isArray() && !warns.isEmpty()) {
            out.put("warnings", warns);
        }
        return out;
    }

    /** toward_a 指的是**人设里第一个**当事人，跟对话里左边那位是同一个人。 */
    private String leanLabel(String lean) {
        return switch (lean) {
            case "toward_a" -> "偏甲方";
            case "toward_b" -> "偏乙方";
            default -> "折中";
        };
    }

    // ── 组装给 Python 的状态 ────────────────────────────────────────

    private Map<String, Object> statePayload(NegotiationEntity e) {
        CaseEntity c = caseService.entity(e.getCaseId())
                .orElseThrow(() -> new NotFound("案子不见了"));
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("case_id", e.getCaseId());
        m.put("summary", c.getSummary());
        m.put("plan", caseService.parse(e.getPlanJson()));
        m.put("personas", caseService.parse(e.getPersonasJson()));
        m.put("turns", caseService.parse(e.getTurnsJson()));
        m.put("max_rounds", e.getMaxRounds());
        // 进度广播（P4）用；Python 不拿它做任何推演
        m.put("neg_id", e.getNegId());
        return m;
    }
}
