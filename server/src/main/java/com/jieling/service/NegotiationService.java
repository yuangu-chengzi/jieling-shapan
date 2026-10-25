package com.jieling.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.jieling.client.PythonClient;
import com.jieling.domain.CaseEntity;
import com.jieling.domain.NegotiationEntity;
import com.jieling.dto.Dtos;
import com.jieling.repo.NegotiationRepo;
import com.jieling.web.NotFound;
import org.springframework.stereotype.Service;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

/**
 * 多轮对抗预演。
 *
 * <p>⚠️ 这里**一轮一轮跑**，不是一个请求跑完整场。
 * 因为调解员要在轮次之间改人设 —— 那是产品的一部分，不是可选项。
 *
 * <p>Java 持有全部状态；Python 无状态，每次把状态整个发过去、拿回下一轮。
 */
@Service
public class NegotiationService {

    private final NegotiationRepo repo;
    private final CaseService caseService;
    private final PythonClient python;
    private final ObjectMapper mapper;

    public NegotiationService(NegotiationRepo repo, CaseService caseService,
                              PythonClient python, ObjectMapper mapper) {
        this.repo = repo;
        this.caseService = caseService;
        this.python = python;
        this.mapper = mapper;
    }

    // ── 创建 ────────────────────────────────────────────────────────

    public Map<String, Object> create(String caseId, List<Dtos.Clause> plan, int maxRounds) {
        CaseEntity c = caseService.entity(caseId)
                .orElseThrow(() -> new NotFound("没有这个案子：" + caseId));

        // 人设从案子里的当事人初始化
        JsonNode parties = caseService.parse(c.getPartiesJson());
        ObjectNode personas = mapper.createObjectNode();
        for (JsonNode p : parties) {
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
        if (personas.size() < 2) {
            throw new IllegalArgumentException("至少要两方当事人");
        }

        String id = "n_" + UUID.randomUUID().toString().replace("-", "").substring(0, 10);
        NegotiationEntity e = new NegotiationEntity(id, caseId, maxRounds,
                caseService.writeJson(plan), personas.toString());
        repo.save(e);
        return view(e);
    }

    // ── 读 ──────────────────────────────────────────────────────────

    public Optional<Map<String, Object>> get(String negId) {
        return repo.findById(negId).map(this::view);
    }

    public List<Map<String, Object>> listByCase(String caseId) {
        return repo.findByCaseIdOrderByCreatedAtDesc(caseId).stream()
                .map(e -> {
                    Map<String, Object> m = new LinkedHashMap<>();
                    m.put("neg_id", e.getNegId());
                    m.put("status", e.getStatus());
                    m.put("round_no", caseService.parse(e.getTurnsJson()).size());
                    m.put("max_rounds", e.getMaxRounds());
                    m.put("created_at", e.getCreatedAt());
                    return m;
                }).toList();
    }

    private Map<String, Object> view(NegotiationEntity e) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("neg_id", e.getNegId());
        m.put("case_id", e.getCaseId());
        m.put("status", e.getStatus());
        m.put("max_rounds", e.getMaxRounds());
        m.put("plan", caseService.parse(e.getPlanJson()));
        m.put("personas", caseService.parse(e.getPersonasJson()));
        JsonNode turns = caseService.parse(e.getTurnsJson());
        m.put("turns", turns);
        m.put("round_no", turns.size());
        if (e.getRecommendationJson() != null) {
            m.put("recommendation", caseService.parse(e.getRecommendationJson()));
        }
        return m;
    }

    // ── 跑一轮 ──────────────────────────────────────────────────────

    public Map<String, Object> step(String negId) throws Exception {
        NegotiationEntity e = repo.findById(negId)
                .orElseThrow(() -> new NotFound("没有这场预演：" + negId));
        if ("done".equals(e.getStatus())) {
            throw new IllegalArgumentException("这场预演已经结束了");
        }
        int round = caseService.parse(e.getTurnsJson()).size();
        if (round >= e.getMaxRounds()) {
            throw new IllegalArgumentException("已经到轮数上限，请点「出推荐方案」");
        }

        Map<String, Object> state = statePayload(e);
        JsonNode resp = python.negotiateStep(state);

        JsonNode turn = resp.get("turn");
        if (turn != null && !turn.isNull()) {
            ArrayNode arr = (ArrayNode) caseService.parse(e.getTurnsJson());
            arr.add(turn);
            e.setTurnsJson(arr.toString());
            e.touch();
            repo.save(e);
        }

        Map<String, Object> out = view(e);
        if (resp.hasNonNull("warning")) {
            out.put("warning", resp.get("warning").asText());
        }
        if (turn == null || turn.isNull()) {
            out.put("warning", resp.path("warning").asText("这一轮没产出结果"));
        }
        return out;
    }

    // ── 改人设 ──────────────────────────────────────────────────────

    public Map<String, Object> updatePersona(String negId, Dtos.PersonaPatch patch) {
        String role = patch.role();
        NegotiationEntity e = repo.findById(negId)
                .orElseThrow(() -> new NotFound("没有这场预演：" + negId));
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
    }

    // ── 出推荐方案 ──────────────────────────────────────────────────

    public Map<String, Object> finish(String negId) throws Exception {
        NegotiationEntity e = repo.findById(negId)
                .orElseThrow(() -> new NotFound("没有这场预演：" + negId));
        if (caseService.parse(e.getTurnsJson()).isEmpty()) {
            throw new IllegalArgumentException("还没有任何对话，先跑几轮");
        }
        JsonNode resp = python.negotiateFinalize(statePayload(e));
        e.setRecommendationJson(resp.get("recommendation").toString());
        e.setStatus("done");
        e.touch();
        repo.save(e);
        return view(e);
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
        return m;
    }
}
