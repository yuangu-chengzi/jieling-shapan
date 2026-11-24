package com.jieling.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.jieling.client.PythonClient;
import com.jieling.domain.AssistantMessageEntity;
import com.jieling.domain.AssistantSessionEntity;
import com.jieling.domain.CaseEntity;
import com.jieling.domain.NegotiationEntity;
import com.jieling.repo.AssistantRepo;
import com.jieling.repo.AssistantSessionRepo;
import com.jieling.repo.NegotiationRepo;
import com.jieling.web.NotFound;
import org.springframework.data.domain.Pageable;
import org.springframework.stereotype.Service;

import java.time.Instant;
import java.util.*;
import java.util.function.Consumer;

/**
 * 调解员的助手。
 *
 * <p>⚠️ 会话状态存在这里（Java 是唯一写者）。Python 无状态 ——
 * 每次把历史整个发过去，拿回这一句。
 *
 * <p>⚠️ 上下文**只放调解员屏幕上已经有的东西**：案情、当事人、当前方案的条款、
 * 最近一次体检/推荐里标出来的问题。不给它额外的信息优势 ——
 * 给了它就会说出「这个系统怎么会知道」的话。
 *
 * <p>⚠️ **不碰方案、不预测当事人反应、不判对错**。那三条写在
 * {@code ai/app/assistant.py} 的提示词里，Java 这边不重复，但也不放松。
 */
@Service
public class AssistantService {

    private final AssistantRepo repo;
    private final AssistantSessionRepo sessionRepo;
    private final NegotiationRepo negotiations;
    private final CaseService cases;
    private final PythonClient python;
    private final ObjectMapper mapper;

    public AssistantService(AssistantRepo repo, AssistantSessionRepo sessionRepo,
                            NegotiationRepo negotiations,
                            CaseService cases, PythonClient python, ObjectMapper mapper) {
        this.repo = repo;
        this.sessionRepo = sessionRepo;
        this.negotiations = negotiations;
        this.cases = cases;
        this.python = python;
        this.mapper = mapper;
    }

    /**
     * 开一个新会话。
     *
     * <p>进案子、点主页助手，都是**新开**（2026-11-22 用户确认：自动开）。
     * 旧会话不删，在「历史会话」里按时间找。
     *
     * @param caseId 可空 —— 主页那个助手没有案子
     */
    public Map<String, Object> startSession(String caseId) {
        String title = null;
        if (caseId != null) {
            title = cases.entity(caseId).map(CaseEntity::getTitle).orElse(null);
        }
        AssistantSessionEntity s = new AssistantSessionEntity(
                "as_" + UUID.randomUUID().toString().replace("-", "").substring(0, 12),
                caseId, title);
        return sessionView(sessionRepo.save(s));
    }

    /**
     * 历史会话：最近的在前。带案子标题快照 —— 案子删了也看得出是哪个案子。
     *
     * <p>⚠️ **一句话没说过的会话不列出来**（2026-11-24 用户反馈：
     * 「点了一下解铃助手什么都不输入就算一个历史会话」）。
     * 前端已经改成「发第一句才建会话」，这里再兜一道 —— 库里已有的空会话也不再露出。
     */
    public List<Map<String, Object>> sessions() {
        return sessionRepo.findAllByOrderByLastAtDesc(Pageable.ofSize(50)).stream()
                .filter(s -> repo.countBySessionId(s.getSessionId()) > 0)
                .map(this::sessionView).toList();
    }

    /** 删掉一场会话（连它的消息一起）。用户要求历史列表里能删（2026-11-24）。 */
    @org.springframework.transaction.annotation.Transactional
    public boolean deleteSession(String sessionId) {
        if (!sessionRepo.existsById(sessionId)) {
            return false;
        }
        repo.deleteBySessionId(sessionId);
        sessionRepo.deleteById(sessionId);
        return true;
    }

    public List<Map<String, Object>> messages(String sessionId) {
        return repo.findBySessionIdOrderByCreatedAtAsc(sessionId).stream()
                .map(this::view).toList();
    }

    private Map<String, Object> sessionView(AssistantSessionEntity s) {
        Map<String, Object> m = new LinkedHashMap<>();
        m.put("session_id", s.getSessionId());
        m.put("case_id", s.getCaseId());
        m.put("case_title", s.getCaseTitle());
        m.put("started_at", s.getStartedAt());
        m.put("last_at", s.getLastAt());
        return m;
    }

    /**
     * 问一句，边生成边推。
     *
     * <p>事件：{@code delta}（增量文字）/ {@code done}（回答 + 条文 + 警告）/ {@code error}。
     *
     * <p>⚠️ 用户那句**先落库再调模型**：模型挂了也要留下「他问过什么」，
     * 否则同一句话会被反复重问。助手那句只在成功后才落库 ——
     * 没答完的半句话存下来，下次读出来会是个残句。
     */
    public void chatStream(String sessionId, String question,
                           Consumer<Map<String, Object>> sink) throws Exception {
        AssistantSessionEntity sess = sessionRepo.findById(sessionId)
                .orElseThrow(() -> new NotFound("没有这个会话：" + sessionId));
        String caseId = sess.getCaseId();
        // 没案子的会话（主页助手）也能问 —— 只是上下文里没有案情/方案
        CaseEntity c = caseId == null ? null : cases.entity(caseId).orElse(null);

        List<AssistantMessageEntity> history = repo.findBySessionIdOrderByCreatedAtAsc(sessionId);
        AssistantMessageEntity userMsg = save(caseId, sessionId, "user", question, null, null);

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("question", question);
        payload.put("history", history.stream()
                .map(m -> Map.of("role", m.getRole(), "content", m.getContent()))
                .toList());
        if (c != null) {
            payload.put("case", caseBlock(c));
            payload.put("plan", currentPlan(caseId));
            payload.put("findings", latestFindings(caseId));
            // ⚠️ 2026-11-22：原来只给「第 N 句」这个数字，助手就只能答
            // 「预演卡在第四句」—— 调解员根本不知道第四句是哪句。
            // 现在把最近几轮的**原话**一起给它，让它引用内容而不是序号。
            payload.put("turns", recentTurns(caseId));
            payload.put("stage", stage(caseId));
        }

        JsonNode[] finalEvent = new JsonNode[1];
        python.streamAssistant(payload, ev -> {
            String type = ev.path("type").asText("");
            if ("delta".equals(type)) {
                sink.accept(Map.of("type", "delta", "text", ev.path("text").asText("")));
            } else if ("done".equals(type)) {
                finalEvent[0] = ev;
            } else if ("error".equals(type)) {
                throw new IllegalStateException(ev.path("message").asText("助手没有回答"));
            }
        });

        JsonNode ev = finalEvent[0];
        String reply = ev == null ? "" : ev.path("reply").asText("");
        JsonNode sources = ev == null ? null : ev.path("sources");
        JsonNode warnings = ev == null ? null : ev.path("warnings");

        AssistantMessageEntity saved = save(caseId, sessionId, "assistant", reply,
                sources, warnings);
        sess.touch();
        sessionRepo.save(sess);

        Map<String, Object> out = view(saved);
        out.put("type", "done");
        // 用户那条的 id 一起回去，前端不用猜
        out.put("user_msg_id", userMsg.getMsgId());
        sink.accept(out);
    }

    /**
     * 从一段大白话里整理出案子（2026-11-24 加的）。
     *
     * <p>流程：用户那句话先落库 → 整个会话的对话发给 Python 抽取 →
     * 助手那句回话也落库（提问，或者「整理好了」）→ 返回结构化草稿。
     *
     * <p>⚠️ 草稿**不落案子表**。要用户确认之后，前端再走 POST /api/cases 建案 ——
     * 助手只负责整理，建不建是他决定的。
     */
    public Map<String, Object> draftCase(String sessionId, String text) throws Exception {
        AssistantSessionEntity sess = sessionRepo.findById(sessionId)
                .orElseThrow(() -> new NotFound("没有这个会话：" + sessionId));
        String caseId = sess.getCaseId();

        AssistantMessageEntity userMsg = save(caseId, sessionId, "user", text, null, null);
        List<AssistantMessageEntity> history = repo.findBySessionIdOrderByCreatedAtAsc(sessionId);

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("messages", history.stream()
                .map(m -> Map.of("role", m.getRole(), "content", m.getContent()))
                .toList());
        JsonNode draft = python.caseDraft(payload);

        boolean ready = draft.path("ready").asBoolean(false);
        List<String> questions = new ArrayList<>();
        for (JsonNode q : draft.path("questions")) {
            if (!q.asText("").isBlank()) {
                questions.add(q.asText());
            }
        }
        String reply = ready
                ? "整理好了，你确认一下就能建案子。"
                : String.join("\n", questions);
        AssistantMessageEntity botMsg = save(caseId, sessionId, "assistant", reply, null, null);
        sess.touch();
        sessionRepo.save(sess);

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("ready", ready);
        out.put("questions", questions);
        out.put("draft", mapper.convertValue(draft, Map.class));
        out.put("messages", List.of(view(userMsg), view(botMsg)));
        return out;
    }

    // ── 上下文 ──────────────────────────────────────────────────────

    private Map<String, Object> caseBlock(CaseEntity c) {
        Map<String, Object> block = new LinkedHashMap<>();
        block.put("title", c.getTitle());
        block.put("summary", c.getSummary());
        List<Map<String, Object>> parties = new ArrayList<>();
        JsonNode arr = cases.parse(c.getPartiesJson());
        if (arr != null && arr.isArray()) {
            for (JsonNode p : arr) {
                Map<String, Object> m = new LinkedHashMap<>();
                m.put("role", p.path("role").asText(""));
                m.put("name", p.path("name").asText(""));
                m.put("position", p.path("position").asText(""));
                // 底线是「仅你可见」的 —— 助手服务于调解员，可以看
                m.put("bottom_line", p.path("bottom_line").asText(""));
                parties.add(m);
            }
        }
        block.put("parties", parties);
        return block;
    }

    /** 当前方案 = 最新一版。调解员手写还没存的，助手看不到 —— 这是已知的缺口。 */
    private List<Map<String, Object>> currentPlan(String caseId) {
        List<NegotiationEntity> negs = negotiations.findByCaseIdOrderByCreatedAtDesc(caseId);
        String json = null;
        if (!negs.isEmpty()) {
            json = negs.get(0).getPlanJson();
        }
        List<Map<String, Object>> out = new ArrayList<>();
        if (json == null) {
            return out;
        }
        JsonNode arr = cases.parse(json);
        if (arr == null || !arr.isArray()) {
            return out;
        }
        for (JsonNode c : arr) {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("clause_id", c.path("clause_id").asText(""));
            m.put("text", c.path("text").asText(""));
            out.add(m);
        }
        return out;
    }

    /**
     * 最近一次推荐方案里标出来的问题。
     *
     * <p>⚠️ 只取 `caution`（代码扫出来的四类问题），**不取接受区间和金额** ——
     * 那些是模拟出来的，本身不稳，助手拿它们当事实说会误导人。
     */
    private List<Map<String, Object>> latestFindings(String caseId) {
        for (NegotiationEntity n : negotiations.findByCaseIdOrderByCreatedAtDesc(caseId)) {
            JsonNode rec = cases.parse(n.getRecommendationJson());
            if (rec == null) {
                continue;
            }
            JsonNode caution = rec.path("caution");
            if (!caution.isArray() || caution.isEmpty()) {
                continue;
            }
            List<Map<String, Object>> out = new ArrayList<>();
            for (JsonNode f : caution) {
                Map<String, Object> m = new LinkedHashMap<>();
                m.put("kind", f.path("kind").asText(""));
                m.put("message", f.path("message").asText(""));
                out.add(m);
            }
            return out;
        }
        return List.of();
    }

    /**
     * 最近一场预演里的原话（最多 8 句，每句截 120 字）。
     *
     * <p>只给说出口的 `speech`，**不给内部状态** —— 内部立场是模拟出来的，
     * 助手拿它当事实说会误导人（和 `latestFindings` 只取 `caution` 是同一个理由）。
     */
    private List<Map<String, Object>> recentTurns(String caseId) {
        List<NegotiationEntity> negs = negotiations.findByCaseIdOrderByCreatedAtDesc(caseId);
        if (negs.isEmpty()) {
            return List.of();
        }
        JsonNode arr = cases.parse(negs.get(0).getTurnsJson());
        if (arr == null || !arr.isArray()) {
            return List.of();
        }
        List<Map<String, Object>> out = new ArrayList<>();
        int from = Math.max(0, arr.size() - 8);
        for (int i = from; i < arr.size(); i++) {
            JsonNode t = arr.get(i);
            String speech = t.path("speech").asText("");
            if (speech.isBlank()) {
                continue;
            }
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("round", t.path("round_no").asInt());
            m.put("speaker", t.path("speaker").asText(""));
            m.put("speech", speech.length() > 120 ? speech.substring(0, 120) + "…" : speech);
            out.add(m);
        }
        return out;
    }

    private String stage(String caseId) {
        List<NegotiationEntity> negs = negotiations.findByCaseIdOrderByCreatedAtDesc(caseId);
        if (negs.isEmpty()) {
            return "还没开始预演（在定起点方案）";
        }
        NegotiationEntity n = negs.get(0);
        if ("done".equals(n.getStatus())) {
            return "一场预演刚跑完，正在看推荐方案";
        }
        return "预演进行中，第 " + (n.getTurnsJson() == null ? 0
                : countTurns(n.getTurnsJson())) + " 句";
    }

    private int countTurns(String turnsJson) {
        JsonNode arr = cases.parse(turnsJson);
        return arr != null && arr.isArray() ? arr.size() : 0;
    }

    // ── 存 ──────────────────────────────────────────────────────────

    private AssistantMessageEntity save(String caseId, String sessionId, String role,
                                        String content, JsonNode sources, JsonNode warnings) {
        AssistantMessageEntity m = new AssistantMessageEntity();
        m.setMsgId("am_" + UUID.randomUUID().toString().replace("-", "").substring(0, 12));
        // caseId 可空（主页助手），但列是非空的 —— 用空串占位，读的时候按会话读，不看它
        m.setCaseId(caseId == null ? "" : caseId);
        m.setSessionId(sessionId);
        m.setRole(role);
        m.setContent(content == null ? "" : content);
        m.setSourcesJson(sources == null || sources.isNull() || !sources.isArray()
                || sources.isEmpty() ? null : sources.toString());
        m.setWarningsJson(warnings == null || warnings.isNull() || !warnings.isArray()
                || warnings.isEmpty() ? null : warnings.toString());
        m.setCreatedAt(Instant.now());
        return repo.save(m);
    }

    private Map<String, Object> view(AssistantMessageEntity m) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("msg_id", m.getMsgId());
        out.put("role", m.getRole());
        out.put("content", m.getContent());
        out.put("sources", m.getSourcesJson() == null ? List.of()
                : mapper.convertValue(cases.parse(m.getSourcesJson()), List.class));
        out.put("warnings", m.getWarningsJson() == null ? List.of()
                : mapper.convertValue(cases.parse(m.getWarningsJson()), List.class));
        out.put("created_at", m.getCreatedAt());
        return out;
    }

    public void deleteByCase(String caseId) {
        repo.deleteByCaseId(caseId);
    }
}
