package com.jieling.web;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
public class HealthController {

    /**
     * 界面右上角显示「模型：xxx」用的。
     *
     * ⚠️ 2026-11-19 之前这里是**写死的** `deepseek-v4-flash`，
     * 模型换了两次它还在显示旧名字 —— 界面上写着 A、实际跑的是 B，
     * 这种错误比不显示更糟。现在从配置读，跟着 .env 的 JIELING_MODEL_PARTY 走。
     */
    private final String llm;

    public HealthController(@Value("${jieling.llm.model:未配置}") String llm) {
        this.llm = llm;
    }

    @GetMapping("/api/health")
    public Map<String, Object> health() {
        return Map.of("status", "ok", "llm", llm, "version", "0.2.0");
    }
}
