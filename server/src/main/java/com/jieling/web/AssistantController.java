package com.jieling.web;

import com.jieling.dto.Dtos;
import com.jieling.service.AssistantService;
import jakarta.validation.Valid;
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
    @GetMapping("/cases/{caseId}/assistant")
    public Map<String, Object> messages(@PathVariable String caseId) {
        return Map.of("messages", service.messages(caseId));
    }

    /**
     * 问一句。**流式**，边想边说。
     *
     * <p>事件：{@code delta}（增量文字）/ {@code done}（回答 + 条文 + 警告）/ {@code error}。
     *
     * <p>⚠️ `done` 里的 `sources` 是**代码查出来的法条原文**，不是模型复述的。
     * 界面上凡是显示条文的，都从这儿取。
     */
    @PostMapping(value = "/cases/{caseId}/assistant",
                 produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter ask(@PathVariable String caseId,
                          @Valid @RequestBody Dtos.AssistantAsk req) {
        SseEmitter emitter = new SseEmitter(120_000L);
        Thread t = new Thread(() -> {
            try {
                service.chatStream(caseId, req.question(), ev -> {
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
        }, "sse-assistant-" + caseId);
        t.setDaemon(true);
        t.start();
        return emitter;
    }
}
