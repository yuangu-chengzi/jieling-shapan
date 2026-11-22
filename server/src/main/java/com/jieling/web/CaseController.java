package com.jieling.web;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.jieling.client.PythonClient;
import com.jieling.domain.CaseEntity;
import com.jieling.dto.Dtos;
import com.jieling.service.CaseService;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** 案子与方案版本。形状严格按 docs/API契约.md。 */
@RestController
@RequestMapping("/api")
public class CaseController {

    private final CaseService service;
    private final PythonClient python;

    public CaseController(CaseService service, PythonClient python) {
        this.service = service;
        this.python = python;
    }

    @GetMapping("/cases")
    public Map<String, Object> list() {
        List<Map<String, Object>> items = service.list();
        return Map.of("cases", items);
    }

    @PostMapping("/cases")
    public ResponseEntity<Map<String, Object>> create(@Valid @RequestBody Dtos.CaseCreate req) {
        String id = service.create(req);
        return ResponseEntity.status(HttpStatus.CREATED).body(Map.of("case_id", id));
    }

    @GetMapping("/cases/{caseId}")
    public Map<String, Object> get(@PathVariable String caseId) {
        Map<String, Object> d = service.detail(caseId)
                .orElseThrow(() -> new NotFound("没有这个案子：" + caseId));
        // 底线写模糊的当事人，界面上要**就地在那一行下面**提醒（2026-11-22 用户要求）。
        // 判定是 Python 的纯规则（不调模型，毫秒级）；Python 挂了就静默跳过 ——
        // 提醒不到不等于案子打不开。
        try {
            d.put("persona_hints", python.personaCheck(
                    Map.of("parties", service.personasOf(
                            service.entity(caseId).orElseThrow()))).get("hints"));
        } catch (Exception ignored) {
            // 拿不到就不显示提示
        }
        return d;
    }

    @PatchMapping("/cases/{caseId}")
    public Map<String, Object> patch(@PathVariable String caseId,
                                     @RequestBody Dtos.CasePatch req) {
        if (!service.patch(caseId, req)) {
            throw new NotFound("没有这个案子：" + caseId);
        }
        return Map.of("case_id", caseId);
    }

    @DeleteMapping("/cases/{caseId}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void delete(@PathVariable String caseId) {
        if (!service.delete(caseId)) {
            throw new NotFound("没有这个案子：" + caseId);
        }
    }

    @PostMapping("/cases/{caseId}/plans")
    public ResponseEntity<Map<String, Object>> createPlan(@PathVariable String caseId,
                                                          @Valid @RequestBody Dtos.PlanCreate req) {
        if (service.entity(caseId).isEmpty()) {
            throw new NotFound("没有这个案子：" + caseId);
        }
        return ResponseEntity.status(HttpStatus.CREATED).body(service.createPlan(caseId, req));
    }

    @GetMapping("/plans/{planId}")
    public Map<String, Object> getPlan(@PathVariable String planId) {
        return service.plan(planId).orElseThrow(() -> new NotFound("没有这个方案版本"));
    }

    /**
     * 底线写模糊了，让模型按案情补一个具体数字。
     *
     * <p>**要调模型**（约 3 秒），所以只在调解员点了「让 AI 给个数」时才走这里 ——
     * 不能进案子就自动调。返回的只是建议，采用与否由前端 PATCH 案子决定。
     */
    @PostMapping("/cases/{caseId}/suggest-bottom-line")
    public JsonNode suggestBottomLine(@PathVariable String caseId,
                                      @Valid @RequestBody Dtos.BottomLineAsk req) throws Exception {
        return python.suggestBottomLine(service.bottomLineInput(caseId, req.role()));
    }

    /** 删掉一个历史版本。预演记录自带方案快照，删了不会影响已跑过的预演。 */
    @DeleteMapping("/plans/{planId}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void deletePlan(@PathVariable String planId) {
        if (!service.deletePlan(planId)) {
            throw new NotFound("没有这个方案版本：" + planId);
        }
    }

    /**
     * AI 起草几份倾向不同的初始方案（预演**之前**用）。
     *
     * <p>⚠️ 结果不落库 —— 这是草稿，调解员选一份填进方案桌，才走「存为版本」。
     */
    @PostMapping("/cases/{caseId}/plan-options")
    public JsonNode planOptions(@PathVariable String caseId,
                                @RequestBody(required = false) Dtos.PlanOptions req)
            throws Exception {
        CaseEntity c = service.entity(caseId)
                .orElseThrow(() -> new NotFound("没有这个案子：" + caseId));
        ObjectNode personas = service.personasOf(c);
        if (personas.size() < 2) {
            throw new IllegalArgumentException("至少要两方当事人才能起草方案");
        }
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("case_id", caseId);
        payload.put("summary", c.getSummary());
        payload.put("parties", personas);
        payload.put("count", req == null || req.count() == null ? 3 : req.count());
        return python.planOptions(payload);
    }

    /**
     * 起草方案的流式版：**写完一份推一份**。
     *
     * <p>三份方案是一次模型调用写出来的（不是三次），所以「已完成 1/3」
     * 只能从流里数 —— 见 {@code ai/app/streamjson.py} 的 {@code JsonArrayExtractor}。
     * 用户不用盯着转圈等 30 秒，第一份十几秒就能看见。
     *
     * <p>事件：{@code writing} / {@code option} / {@code done} / {@code error}。
     * 前端**必须先按 {@code index} 占好位置**再往里填，否则三份会跳来跳去。
     */
    @PostMapping(value = "/cases/{caseId}/plan-options-stream",
                 produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter planOptionsStream(@PathVariable String caseId) {
        CaseEntity c = service.entity(caseId)
                .orElseThrow(() -> new NotFound("没有这个案子：" + caseId));
        ObjectNode personas = service.personasOf(c);
        if (personas.size() < 2) {
            throw new IllegalArgumentException("至少要两方当事人才能起草方案");
        }
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("case_id", caseId);
        payload.put("summary", c.getSummary());
        payload.put("parties", personas);
        payload.put("count", 3);

        SseEmitter emitter = new SseEmitter(180_000L);
        Thread t = new Thread(() -> {
            try {
                python.streamPlanOptions(payload, ev -> {
                    try {
                        emitter.send(SseEmitter.event().data(ev, MediaType.APPLICATION_JSON));
                    } catch (Exception ex) {
                        throw new IllegalStateException("写 SSE 失败：" + ex.getMessage(), ex);
                    }
                });
                emitter.complete();
            } catch (Exception ex) {
                try {
                    emitter.send(SseEmitter.event()
                            .data(Map.of("type", "error", "message", String.valueOf(ex.getMessage())),
                                    MediaType.APPLICATION_JSON));
                } catch (Exception ignored) {
                    // 前端可能已经断开
                }
                emitter.completeWithError(ex);
            }
        }, "sse-options-" + caseId);
        t.setDaemon(true);
        t.start();
        return emitter;
    }

    /**
     * 给一份方案做体检：哪些条款摆上桌会被打回。
     *
     * <p>⚠️ **不调模型**，走的是纯规则（`ai/app/plan_check.py`），几十毫秒。
     * 调解员手上本来就有方案，不该非得跑完一整场预演才看得到问题。
     */
    @PostMapping("/cases/{caseId}/plan-check")
    public JsonNode planCheck(@PathVariable String caseId,
                              @Valid @RequestBody Dtos.PlanCheck req) throws Exception {
        CaseEntity c = service.entity(caseId)
                .orElseThrow(() -> new NotFound("没有这个案子：" + caseId));
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("clauses", req.clauses());
        payload.put("parties", service.personasOf(c));
        return python.planCheck(payload);
    }

    /**
     * 查法条和类案。**不调模型**，纯 BM25，毫秒级。
     *
     * <p>挂在案件下面而不是做成全局接口：调解员永远是从「哪个案子」出发去问的，
     * 案子决定了他关心什么（谈采光的案子给他端上物业费条款，等于没查）。
     *
     * <p>⚠️ {@code includeOutcome} 只在给调解员看的时候为 true。
     * 判决结果是答案，进到模拟当事人嘴里，整场预演就废了。
     */
    @PostMapping("/cases/{caseId}/law-search")
    public JsonNode lawSearch(@PathVariable String caseId,
                              @Valid @RequestBody Dtos.LawSearch req) throws Exception {
        service.entity(caseId).orElseThrow(() -> new NotFound("没有这个案子：" + caseId));
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("query", req.query());
        payload.put("top_k", req.topK() == null ? 5 : req.topK());
        payload.put("include_outcome", Boolean.TRUE.equals(req.includeOutcome()));
        return python.lawSearch(payload);
    }

    @GetMapping("/runs/{runId}")
    public Map<String, Object> getRun(@PathVariable String runId) {
        return service.run(runId).orElseThrow(() -> new NotFound("没有这条预演记录"));
    }
}
