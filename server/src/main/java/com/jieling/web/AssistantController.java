package com.jieling.web;

import com.jieling.dto.Dtos;
import com.jieling.service.AssistantService;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.util.List;
import java.util.Map;

/**
 * 调解员的助手。
 *
 * <p>⚠️ 它的三条边界写在 {@code ai/app/assistant.py} 里：
 * 不写方案、不预测当事人反应、不判断谁对谁错。接口这边不重复，但也不放松。
 */
@RestController
@RequestMapping("/api")
public class AssistantController {

    private final AssistantService service;

    public AssistantController(AssistantService service) {
        this.service = service;
    }

    /** 这个案子的对话记录。重开面板时用。 */
    /**
     * 开一个会话。进案子、点主页助手都是新开（2026-11-22 用户确认：自动开）。
     * `case_id` 可以不传 —— 那就没有案子上下文。
     */
    @PostMapping("/assistant/sessions")
    public Map<String, Object> startSession(
            @RequestBody(required = false) Dtos.SessionStart req) {
        return service.startSession(req == null ? null : req.caseId());
    }

    /** 历史会话（带时间和案子标题快照） */
    @GetMapping("/assistant/sessions")
    public Map<String, Object> sessions() {
        return Map.of("sessions", service.sessions());
    }

    /** 从一段描述整理出案子。**只整理，不建** —— 用户确认后前端再建。 */
    @PostMapping("/assistant/sessions/{sessionId}/case-draft")
    public Map<String, Object> caseDraft(@PathVariable String sessionId,
                                         @Valid @RequestBody Dtos.CaseDraftAsk req) throws Exception {
        return service.draftCase(sessionId, req.text());
    }

    @DeleteMapping("/assistant/sessions/{sessionId}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void deleteSession(@PathVariable String sessionId) {
        if (!service.deleteSession(sessionId)) {
            throw new NotFound("没有这个会话：" + sessionId);
        }
    }

    @GetMapping("/assistant/sessions/{sessionId}")
    public Map<String, Object> messages(@PathVariable String sessionId) {
        return Map.of("messages", service.messages(sessionId));
    }

    /**
     * 问一句。**流式**，边想边说。
     *
     * <p>事件：{@code delta}（增量文字）/ {@code done}（回答 + 条文 + 警告）/ {@code error}。
     *
     * <p>⚠️ `done` 里的 `sources` 是**代码查出来的法条原文**，不是模型复述的。
     * 界面上凡是显示条文的，都从这儿取。
     */
    @PostMapping(value = "/assistant/sessions/{sessionId}/ask",
                 produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter ask(@PathVariable String sessionId,
                          @Valid @RequestBody Dtos.AssistantAsk req) {
        SseEmitter emitter = new SseEmitter(120_000L);
        Thread t = new Thread(() -> {
            try {
                service.chatStream(sessionId, req.question(), req.negId(), ev -> {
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
        }, "sse-assistant-" + sessionId);
        t.setDaemon(true);
        t.start();
        return emitter;
    }
}
