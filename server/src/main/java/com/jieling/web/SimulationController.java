package com.jieling.web;

import com.jieling.dto.Dtos;
import com.jieling.service.CaseService;
import com.jieling.service.SimulationService;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.Map;

@RestController
@RequestMapping("/api")
public class SimulationController {

    private final SimulationService simulations;
    private final CaseService cases;

    public SimulationController(SimulationService simulations, CaseService cases) {
        this.simulations = simulations;
        this.cases = cases;
    }

    @PostMapping("/simulate")
    public ResponseEntity<Map<String, Object>> simulate(@Valid @RequestBody Dtos.Simulate req) {
        if (cases.entity(req.caseId()).isEmpty()) {
            throw new NotFound("没有这个案子：" + req.caseId());
        }
        return ResponseEntity.status(HttpStatus.ACCEPTED)
                .body(simulations.start(req.caseId(), req.planId(), req.plan()));
    }

    @GetMapping("/jobs/{jobId}")
    public Map<String, Object> job(@PathVariable String jobId) {
        return simulations.job(jobId).orElseThrow(() -> new NotFound("没有这个作业"));
    }
}
