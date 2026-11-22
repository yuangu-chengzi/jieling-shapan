package com.jieling.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.jieling.domain.CaseEntity;
import com.jieling.domain.PlanEntity;
import com.jieling.domain.RunEntity;
import com.jieling.dto.Dtos;
import com.jieling.repo.AssistantRepo;
import com.jieling.repo.CaseRepo;
import com.jieling.repo.PlanRepo;
import com.jieling.repo.NegotiationRepo;
import com.jieling.repo.RunRepo;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

/** 案子与方案版本。Java 是唯一写者，所有落库都在这里。 */
@Service
public class CaseService {

    private final CaseRepo cases;
    private final PlanRepo plans;
    private final RunRepo runs;
    private final NegotiationRepo negotiations;
    private final AssistantRepo assistant;
    private final ObjectMapper mapper;

    public CaseService(CaseRepo cases, PlanRepo plans, RunRepo runs,
                       NegotiationRepo negotiations, AssistantRepo assistant,
                       ObjectMapper mapper) {
        this.cases = cases;
        this.plans = plans;
        this.runs = runs;
        this.negotiations = negotiations;
        this.assistant = assistant;
        this.mapper = mapper;
    }

    // ── 案子 ────────────────────────────────────────────────────────

    public List<Map<String, Object>> list() {
        List<Map<String, Object>> out = new ArrayList<>();
        for (CaseEntity c : cases.findAllByOrderByUpdatedAtDesc()) {
            out.add(summaryOf(c));
        }
        return out;
    }

    private Map<String, Object> summaryOf(CaseEntity c) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("case_id", c.getCaseId());
        m.put("title", c.getTitle());
        m.put("summary", c.getSummary());
        m.put("parties", parse(c.getPartiesJson()));
        m.put("run_count", runs.countByCaseId(c.getCaseId()));
        m.put("created_at", c.getCreatedAt());
        m.put("updated_at", c.getUpdatedAt());
        return m;
    }

    public Optional<Map<String, Object>> detail(String caseId) {
        return cases.findById(caseId).map(c -> {
            Map<String, Object> m = summaryOf(c);
            m.put("plans", plans.findByCaseIdOrderByVersionAsc(caseId).stream()
                    .map(this::planView).toList());
            m.put("runs", runs.findByCaseIdOrderByCreatedAtDesc(caseId, PageRequest.of(0, 30))
                    .stream().map(this::runView).toList());
            return m;
        });
    }

    @Transactional
    public String create(Dtos.CaseCreate req) {
        String id = "c_" + UUID.randomUUID().toString().replace("-", "").substring(0, 10);
        String partiesJson = writeParties(req.parties());
        cases.save(new CaseEntity(id, req.title().trim(),
                req.summary() == null ? "" : req.summary().trim(), partiesJson));
        return id;
    }

    @Transactional
    public boolean patch(String caseId, Dtos.CasePatch req) {
        Optional<CaseEntity> found = cases.findById(caseId);
        if (found.isEmpty()) {
            return false;
        }
        CaseEntity c = found.get();
        if (req.title() != null && !req.title().isBlank()) {
            c.setTitle(req.title().trim());
        }
        if (req.summary() != null) {
            c.setSummary(req.summary().trim());
        }
        if (req.parties() != null && req.parties().size() >= 2) {
            c.setPartiesJson(writeParties(req.parties()));
        }
        c.touch();
        cases.save(c);
        return true;
    }

    @Transactional
    public boolean delete(String caseId) {
        if (!cases.existsById(caseId)) {
            return false;
        }
        negotiations.deleteByCaseId(caseId);
        runs.deleteByCaseId(caseId);
        plans.deleteByCaseId(caseId);
        assistant.deleteByCaseId(caseId);
        cases.deleteById(caseId);
        return true;
    }

    // ── 方案版本 ────────────────────────────────────────────────────

    @Transactional
    public Map<String, Object> createPlan(String caseId, Dtos.PlanCreate req) {
        return planView(createPlanEntity(caseId, req.clauses(), req.note()));
    }

    /**
     * 存一个新版本，返回实体。
     *
     * <p>方案调整（NegotiationService）也走这里 —— 手工存版本和 AI 调整出来的版本
     * 必须是同一套规则，否则版本号迟早撞车。
     */
    @Transactional
    public PlanEntity createPlanEntity(String caseId, List<Dtos.Clause> clauses, String note) {
        int next = plans.countByCaseId(caseId) + 1;
        String id = "p_" + UUID.randomUUID().toString().replace("-", "").substring(0, 10);
        PlanEntity p = new PlanEntity(id, caseId, next, writeJson(clauses), note);
        plans.save(p);
        cases.findById(caseId).ifPresent(c -> { c.touch(); cases.save(c); });
        return p;
    }

    /**
     * 删掉一个方案版本。
     *
     * <p>预演记录里存了**当时那一版方案的内容快照**（`NegotiationEntity.planJson`），
     * 所以删版本不会把历史预演弄空 —— 它们本来就不依赖这张表。
     */
    @Transactional
    public boolean deletePlan(String planId) {
        if (!plans.existsById(planId)) {
            return false;
        }
        plans.deleteById(planId);
        return true;
    }

    public Optional<Map<String, Object>> plan(String planId) {
        return plans.findById(planId).map(p -> {
            Map<String, Object> m = planView(p);
            m.put("case_id", p.getCaseId());
            return m;
        });
    }

    public Map<String, Object> planView(PlanEntity p) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("plan_id", p.getPlanId());
        m.put("version", p.getVersion());
        m.put("clauses", parse(p.getClausesJson()));
        m.put("note", p.getNote());
        m.put("created_at", p.getCreatedAt());
        return m;
    }

    // ── 预演记录 ────────────────────────────────────────────────────

    public Optional<Map<String, Object>> run(String runId) {
        return runs.findById(runId).map(r -> {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("run_id", r.getRunId());
            m.put("case_id", r.getCaseId());
            if (r.getPlanId() != null) {
                m.put("plan_id", r.getPlanId());
            }
            m.put("clauses", parse(r.getClausesJson()));
            m.put("status", r.getStatus());
            if (r.getResultJson() != null) {
                m.put("result", parse(r.getResultJson()));
            }
            if (r.getError() != null) {
                m.put("error", r.getError());
            }
            m.put("created_at", r.getCreatedAt());
            return m;
        });
    }

    private Map<String, Object> runView(RunEntity r) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("run_id", r.getRunId());
        m.put("status", r.getStatus());
        m.put("created_at", r.getCreatedAt());
        if (r.getPlanId() != null) {
            m.put("plan_id", r.getPlanId());
        }
        JsonNode res = r.getResultJson() == null ? null : parse(r.getResultJson());
        if (res != null && res.has("judge")) {
            JsonNode judge = res.get("judge");
            if (judge.has("overall")) {
                m.put("overall", judge.get("overall").asText());
            }
            if (judge.has("rejection_points")) {
                m.put("rejection_count", judge.get("rejection_points").size());
            }
        }
        return m;
    }

    // ── 工具 ────────────────────────────────────────────────────────

    public Optional<CaseEntity> entity(String caseId) {
        return cases.findById(caseId);
    }

    public JsonNode parse(String json) {
        try {
            return mapper.readTree(json == null ? "[]" : json);
        } catch (Exception e) {
            return mapper.createArrayNode();
        }
    }

    public String writeParties(List<Dtos.Party> parties) {
        return writeJson(parties);
    }

    public String writeJson(Object o) {
        try {
            return mapper.writeValueAsString(o);
        } catch (Exception e) {
            throw new IllegalStateException("序列化失败", e);
        }
    }

    /**
     * 当事人的设定，按 role 做键：{@code {"甲方": {...}, "乙方": {...}}}。
     *
     * <p>预演和方案起草都从这里取 —— 两处各写一份，迟早对不上。
     */
    public ObjectNode personasOf(CaseEntity c) {
        ObjectNode personas = mapper.createObjectNode();
        for (JsonNode p : parse(c.getPartiesJson())) {
            ObjectNode one = mapper.createObjectNode();
            one.put("name", p.path("name").asText());
            one.put("role", p.path("role").asText());
            one.put("position", p.path("position").asText(""));
            one.put("bottom_line", p.path("bottom_line").asText(""));
            one.set("life_situation", p.path("life_situation").isArray()
                    ? p.get("life_situation") : mapper.createArrayNode());
            one.put("notes", p.path("notes").asText(""));
            personas.set(p.path("role").asText(), one);
        }
        return personas;
    }

    /**
     * 给「补底线」用的输入：案情 + 两方人设 + 补谁。
     *
     * <p>和 {@link #simulationInput} 一样，Python 那边是无状态的，得把上下文整套传过去。
     */
    public Map<String, Object> bottomLineInput(String caseId, String role) {
        CaseEntity c = cases.findById(caseId)
                .orElseThrow(() -> new IllegalArgumentException("没有这个案子：" + caseId));
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("summary", c.getSummary());
        m.put("parties", personasOf(c));
        m.put("role", role);
        return m;
    }

    /** 给预演服务用：把一个案子的实体整理成 Python 需要的输入。 */
    public Map<String, Object> simulationInput(CaseEntity c, List<Dtos.Clause> clauseList) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("case_id", c.getCaseId());
        m.put("summary", c.getSummary());
        m.put("parties", parse(c.getPartiesJson()));
        m.put("plan", clauseList);
        return m;
    }

    public Instant now() {
        return Instant.now();
    }
}
