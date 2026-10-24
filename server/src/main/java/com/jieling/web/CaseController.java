package com.jieling.web;

import com.jieling.dto.Dtos;
import com.jieling.service.CaseService;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/** 案子与方案版本。形状严格按 docs/API契约.md。 */
@RestController
@RequestMapping("/api")
public class CaseController {

    private final CaseService service;

    public CaseController(CaseService service) {
        this.service = service;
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

    @GetMapping("/runs/{runId}")
    public Map<String, Object> getRun(@PathVariable String runId) {
        return service.run(runId).orElseThrow(() -> new NotFound("没有这条预演记录"));
    }
}
