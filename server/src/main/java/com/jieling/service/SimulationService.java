package com.jieling.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.jieling.client.PythonClient;
import com.jieling.domain.CaseEntity;
import com.jieling.domain.RunEntity;
import com.jieling.dto.Dtos;
import com.jieling.repo.RunRepo;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 预演调度。
 *
 * <p>Java 负责：建 run 记录、管 job 状态、调 Python、把结果落库。
 * Python 负责：跑那三次模型调用，边跑边推进度。**Python 不写任何业务表。**
 *
 * <p>用虚拟线程跑阻塞调用 —— 预演要 30~40 秒，不能占住 Tomcat 的工作线程。
 */
@Service
public class SimulationService {

    private static final Logger log = LoggerFactory.getLogger(SimulationService.class);

    private static final Map<String, String> STEP_LABELS = Map.of(
            "party_a", "甲方正在逐条反应",
            "party_b", "乙方正在逐条反应",
            "judge", "裁判正在汇总",
            "done", "完成");

    private static final Map<String, Double> PROGRESS = Map.of(
            "party_a", 0.35, "party_b", 0.70, "judge", 0.95, "done", 1.0);

    private final Map<String, Map<String, Object>> jobs = new ConcurrentHashMap<>();
    private final ExecutorService executor = Executors.newVirtualThreadPerTaskExecutor();

    private final PythonClient python;
    private final CaseService caseService;
    private final RunRepo runs;

    public SimulationService(PythonClient python, CaseService caseService, RunRepo runs) {
        this.python = python;
        this.caseService = caseService;
        this.runs = runs;
    }

    /** 提交预演。立刻返回，不等待。 */
    public Map<String, Object> start(String caseId, String planId, List<Dtos.Clause> clauses) {
        Optional<CaseEntity> found = caseService.entity(caseId);
        if (found.isEmpty()) {
            throw new IllegalArgumentException("没有这个案子：" + caseId);
        }
        CaseEntity entity = found.get();

        String runId = "r_" + UUID.randomUUID().toString().replace("-", "").substring(0, 10);
        String jobId = "j_" + System.currentTimeMillis() + "_"
                + UUID.randomUUID().toString().replace("-", "").substring(0, 4);

        RunEntity run = new RunEntity(runId, caseId, planId,
                caseService.writeJson(clauses));
        runs.save(run);

        Map<String, Object> job = new LinkedHashMap<>();
        job.put("job_id", jobId);
        job.put("run_id", runId);
        job.put("status", "running");
        job.put("step", "party_a");
        job.put("step_label", STEP_LABELS.get("party_a"));
        job.put("progress", 0.05);
        job.put("result", null);
        job.put("error", null);
        jobs.put(jobId, job);

        Map<String, Object> input = caseService.simulationInput(entity, clauses);

        executor.submit(() -> execute(jobId, runId, input));

        return Map.of("job_id", jobId, "run_id", runId);
    }

    private void execute(String jobId, String runId, Map<String, Object> input) {
        try {
            python.streamSimulate(input, event -> handleEvent(jobId, runId, event));
        } catch (Exception e) {
            log.warn("预演失败 {}", runId, e);
            fail(jobId, runId, e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage());
        }
    }

    @SuppressWarnings("unchecked")
    private void handleEvent(String jobId, String runId, JsonNode event) {
        String type = event.path("type").asText();
        Map<String, Object> job = jobs.get(jobId);
        if (job == null) {
            return;
        }
        switch (type) {
            case "step" -> {
                String step = event.path("step").asText();
                Object existing = job.get("result");
                // 必须是 final 才能被 lambda 捕获 —— Java 不允许捕获被重新赋值的局部变量
                final Map<String, Object> result = existing instanceof Map
                        ? (Map<String, Object>) existing
                        : new LinkedHashMap<>();
                job.put("result", result);
                if (event.has("payload") && event.get("payload").isObject()) {
                    event.get("payload").fields().forEachRemaining(e ->
                            result.put(e.getKey(), caseService.parse(e.getValue().toString())));
                }
                job.put("step", step);
                job.put("step_label", STEP_LABELS.getOrDefault(step, step));
                job.put("progress", PROGRESS.getOrDefault(step, 0.5));
            }
            case "done" -> {
                JsonNode result = event.get("result");
                job.put("status", "done");
                job.put("step", "done");
                job.put("step_label", STEP_LABELS.get("done"));
                job.put("progress", 1.0);
                job.put("result", caseService.parse(result.toString()));
                runs.findById(runId).ifPresent(r -> {
                    r.finish(result.toString(), null);
                    runs.save(r);
                });
            }
            case "error" -> fail(jobId, runId, event.path("message").asText("预演失败"));
            default -> log.debug("忽略未知事件类型：{}", type);
        }
    }

    private void fail(String jobId, String runId, String message) {
        Map<String, Object> job = jobs.get(jobId);
        if (job != null) {
            job.put("status", "failed");
            Map<String, Object> err = new LinkedHashMap<>();
            err.put("code", "simulate_failed");
            err.put("message", message);
            job.put("error", err);
        }
        runs.findById(runId).ifPresent(r -> {
            r.finish(null, message);
            runs.save(r);
        });
    }

    public Optional<Map<String, Object>> job(String jobId) {
        return Optional.ofNullable(jobs.get(jobId));
    }
}
