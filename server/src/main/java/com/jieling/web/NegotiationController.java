package com.jieling.web;

import com.jieling.dto.Dtos;
import com.jieling.service.NegotiationService;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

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
                .body(service.create(req.caseId(), req.planId(), req.plan(), rounds));
    }

    @GetMapping("/negotiations/{negId}")
    public Map<String, Object> get(@PathVariable String negId) {
        return service.get(negId).orElseThrow(() -> new NotFound("没有这场预演：" + negId));
    }

    /** 进度广播（P4）：这一场现在跑到哪了。只读 Redis，不调模型。 */
    @GetMapping("/negotiations/{negId}/progress")
    public Map<String, Object> progress(@PathVariable String negId) throws Exception {
        return service.progress(negId);
    }

    /**
     * 任务队列（P4 完整版）：把「跑一句」丢进 Redis，立刻返回 job_id。
     *
     * <p>worker 独立执行；Java 重启不影响这一步跑完。
     */
    @PostMapping("/negotiations/{negId}/jobs/step")
    public Map<String, Object> startStepJob(@PathVariable String negId) throws Exception {
        return service.startStepJob(negId);
    }

    /** 把「出推荐方案」丢进队列。 */
    @PostMapping("/negotiations/{negId}/jobs/finish")
    public Map<String, Object> startFinishJob(@PathVariable String negId) throws Exception {
        return service.startFinishJob(negId);
    }

    /**
     * 敏感度扫描（P6）：只改某一方的底线，跑 N 条各出一份结论，
     * 看「哪条底线一动，判断就翻」。
     *
     * <p>⚠️ 从这场预演的开头重跑前 2 轮，不改这一场的对话；
     * 结果单独存，由 {@code GET /api/negotiation-jobs/{jobId}} 轮询拿到。
     */
    @PostMapping("/negotiations/{negId}/sensitivity")
    public Map<String, Object> startSensitivity(@PathVariable String negId,
                                                @Valid @RequestBody Dtos.SensitivityCreate req)
            throws Exception {
        return service.startSensitivity(negId, req);
    }

    /**
     * 任务状态。done / interrupted 时会顺手把结果落库，并带回最新状态。
     *
     * <p>⚠️ 路径不能是 `/jobs/{id}` —— 那是旧版异步预演（SimulationController）的。
     */
    @GetMapping("/negotiation-jobs/{jobId}")
    public Map<String, Object> jobStatus(@PathVariable String jobId) throws Exception {
        return service.jobStatus(jobId);
    }

    /**
     * 分叉实验（P5）：从同一条对话历史分两支，各改一个人设。
     *
     * <p>两支是普通的预演记录，后续 step / finish 全走已有接口。
     */
    @PostMapping("/negotiations/{negId}/forks")
    public Map<String, Object> fork(@PathVariable String negId,
                                    @Valid @RequestBody Dtos.ForkCreate req) {
        return service.fork(negId, req);
    }

    @GetMapping("/negotiations/{negId}/forks")
    public Map<String, Object> forks(@PathVariable String negId) {
        return Map.of("forks", service.forks(negId));
    }

    @PostMapping("/negotiations/{negId}/step")
    public Map<String, Object> step(@PathVariable String negId) throws Exception {
        return service.step(negId);
    }

    /**
     * 流式版：边生成边把「当事人正在说什么」推给前端。
     *
     * <p>SSE 事件：{@code delta}（<b>到目前为止的整句话</b>，不是增量）
     * 若干条，然后一条 {@code turn}（结构同 {@code /step} 的返回），
     * 出错时推一条 {@code error}。
     *
     * <p>⚠️ 用 POST 是因为要带 negId，但 SSE 是 GET 语义 —— 这里靠
     * Spring 的 {@link org.springframework.web.servlet.mvc.method.annotation.SseEmitter}
     * 在 POST 上开流，前端用 fetch + ReadableStream 读，不用 EventSource。
     */
    @PostMapping(value = "/negotiations/{negId}/step-stream",
                 produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter stepStream(@PathVariable String negId) {
        // 一次模型调用 p50 约 8 秒，留够余量；超时就断，别让前端挂死
        SseEmitter emitter = new SseEmitter(180_000L);
        Thread t = new Thread(() -> {
            try {
                service.stepStream(negId, ev -> {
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
                    // 前端可能已经断开，推不出去就算了
                }
                emitter.completeWithError(ex);
            }
        }, "sse-step-" + negId);
        t.setDaemon(true);
        t.start();
        return emitter;
    }

    /**
     * 处理一句被拦下来的越界让步（P2）。
     *
     * <p>body：{@code {"decision": "accept" | "retry"}}。
     * 接受风险的那一句会落进对话，推荐方案里永久带 ⚠️；重跑会带着加重约束
     * 让同一方再说一次。
     */
    @PostMapping("/negotiations/{negId}/resume")
    public Map<String, Object> resume(@PathVariable String negId,
                                      @Valid @RequestBody Dtos.Resume req) throws Exception {
        return service.resume(negId, req.decision());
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

    /**
     * 看完预演，把方案往某个方向调一次。
     *
     * <p>**会直接存成一个新版本**，响应里带回新版本和逐条改动 ——
     * 逐条改动是 Python 那边用代码 diff 出来的，不是模型自述的。
     */
    @PostMapping("/negotiations/{negId}/revise")
    public Map<String, Object> revise(@PathVariable String negId,
                                      @Valid @RequestBody Dtos.Revise req) throws Exception {
        return service.revise(negId, req.lean(), req.note(), req.base());
    }

    /** 删掉一场预演记录。版本和会话都能删了，这个也该能（2026-11-24） */
    @DeleteMapping("/negotiations/{negId}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void delete(@PathVariable String negId) {
        if (!service.delete(negId)) {
            throw new NotFound("没有这场预演：" + negId);
        }
    }

    @GetMapping("/cases/{caseId}/negotiations")
    public Map<String, Object> listByCase(@PathVariable String caseId) {
        List<Map<String, Object>> items = service.listByCase(caseId);
        return Map.of("negotiations", items);
    }
}
