package com.jieling.web;

import com.fasterxml.jackson.databind.JsonNode;
import com.jieling.client.PythonClient;
import com.jieling.dto.Dtos;
import com.jieling.service.CaseService;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;

import java.util.Map;

/** 单句分析：Java 不收状态，只转发给 Python 并原样返回。 */
@RestController
@RequestMapping("/api")
public class AnalyzeController {

    private final PythonClient python;
    private final CaseService cases;

    public AnalyzeController(PythonClient python, CaseService cases) {
        this.python = python;
        this.cases = cases;
    }

    @PostMapping("/analyze")
    public JsonNode analyze(@Valid @RequestBody Dtos.Analyze req) throws Exception {
        if (cases.entity(req.caseId()).isEmpty()) {
            throw new NotFound("没有这个案子：" + req.caseId());
        }
        return python.analyze(Map.of(
                "case_id", req.caseId(),
                "party", req.party(),
                "text", req.text()));
    }
}
