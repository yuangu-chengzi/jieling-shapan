package com.jieling.web;

import com.jieling.dto.Dtos;
import com.jieling.service.NegotiationService;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/**
 * 多轮对抗预演。
 *
 * <p>⚠️ **一轮一个请求**，不是一个请求跑完整场 ——
 * 因为调解员要在轮次之间改人设，那是产品的一部分。
 */
@RestController
@RequestMapping("/api")
public class NegotiationController {

    private final NegotiationService service;

    public NegotiationController(NegotiationService service) {
        this.service = service;
    }

    @PostMapping("/negotiations")
    public ResponseEntity<Map<String, Object>> create(@Valid @RequestBody Dtos.NegotiateCreate req) {
        int rounds = req.maxRounds() == null ? 6 : Math.max(2, Math.min(12, req.maxRounds()));
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(service.create(req.caseId(), req.plan(), rounds));
    }

    @GetMapping("/negotiations/{negId}")
    public Map<String, Object> get(@PathVariable String negId) {
        return service.get(negId).orElseThrow(() -> new NotFound("没有这场预演：" + negId));
    }

    @PostMapping("/negotiations/{negId}/step")
    public Map<String, Object> step(@PathVariable String negId) throws Exception {
        return service.step(negId);
    }

    @PatchMapping("/negotiations/{negId}/personas")
    public Map<String, Object> updatePersona(@PathVariable String negId,
                                             @Valid @RequestBody Dtos.PersonaPatch patch) {
        return service.updatePersona(negId, patch);
    }

    @PostMapping("/negotiations/{negId}/finish")
    public Map<String, Object> finish(@PathVariable String negId) throws Exception {
        return service.finish(negId);
    }

    @GetMapping("/cases/{caseId}/negotiations")
    public Map<String, Object> listByCase(@PathVariable String caseId) {
        List<Map<String, Object>> items = service.listByCase(caseId);
        return Map.of("negotiations", items);
    }
}
