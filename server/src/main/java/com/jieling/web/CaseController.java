package com.jieling.web;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.jieling.client.PythonClient;
import com.jieling.domain.CaseEntity;
import com.jieling.dto.Dtos;
import com.jieling.service.CaseService;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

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
        return service.detail(caseId).orElseThrow(() -> new NotFound("没有这个案子：" + caseId));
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

    @GetMapping("/runs/{runId}")
    public Map<String, Object> getRun(@PathVariable String runId) {
        return service.run(runId).orElseThrow(() -> new NotFound("没有这条预演记录"));
    }
}
