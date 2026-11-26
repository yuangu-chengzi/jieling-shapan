package com.jieling.client;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.function.Consumer;

/**
 * 调 Python 服务。
 *
 * <p>边界：Python **无状态**，一次调用一个纯函数，不碰业务表。
 * 这里只发请求、读响应，不做任何业务判断。
 *
 * <p>预演用**流式**读 —— Python 每完成一步推一行 NDJSON，
 * 我们转发给前端，用户就不用干等 30 秒。
 */
@Component
public class PythonClient {

    private static final Logger log = LoggerFactory.getLogger(PythonClient.class);

    private final HttpClient http = HttpClient.newBuilder()
            // ⚠️ 必须锁 HTTP/1.1。
            // 默认会让客户端尝试 HTTP/2 升级（h2c），uvicorn 是纯 HTTP/1.1，
            // 升级握手会把请求体吃掉 —— 服务端收到的是空 body，报 422。
            // 这个坑排查了半天：日志里请求体明明是完整的 281 字节。
            .version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(Duration.ofSeconds(10))
            .build();
    private final ObjectMapper mapper;
    private final String baseUrl;
    private final int timeoutSeconds;

    public PythonClient(ObjectMapper mapper,
                        @Value("${jieling.python.base-url}") String baseUrl,
                        @Value("${jieling.python.timeout-seconds:180}") int timeoutSeconds) {
        this.mapper = mapper;
        this.baseUrl = baseUrl.endsWith("/") ? baseUrl.substring(0, baseUrl.length() - 1) : baseUrl;
        this.timeoutSeconds = timeoutSeconds;
    }

    /** 分析一句话。同步返回，约 10 秒。 */
    public JsonNode analyze(Object body) throws IOException, InterruptedException {
        HttpRequest req = HttpRequest.newBuilder(URI.create(baseUrl + "/internal/analyze"))
                .header("Content-Type", "application/json; charset=utf-8")
                .timeout(Duration.ofSeconds(timeoutSeconds))
                .POST(HttpRequest.BodyPublishers.ofString(
                        mapper.writeValueAsString(body), StandardCharsets.UTF_8))
                .build();
        HttpResponse<String> resp = http.send(req, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        if (resp.statusCode() / 100 != 2) {
            throw new IOException("Python 分析失败（HTTP " + resp.statusCode() + "）：" + resp.body());
        }
        return mapper.readTree(resp.body());
    }

    /** 跑一轮对抗预演。状态整个发过去，拿回下一轮。 */
    public JsonNode negotiateStep(Object body) throws IOException, InterruptedException {
        return postJson("/internal/negotiate/step", body);
    }

    /** 处理一句被拦下来的越界让步：accept / retry。 */
    public JsonNode negotiateResume(Object body) throws IOException, InterruptedException {
        return postJson("/internal/negotiate/resume", body);
    }

    /** 读一场预演的进度（P4 进度广播）。**不调模型**，只读 Redis。 */
    public JsonNode negotiateProgress(String negId) throws IOException, InterruptedException {
        // 短超时：前端每 1.5 秒轮询，不能让一次卡住 3 分钟
        return getJson("/internal/negotiate/progress/"
                + java.net.URLEncoder.encode(negId, StandardCharsets.UTF_8), 8);
    }

    /** 读结果 outbox（Java 重启后自愈用）。只读 Redis。 */
    public JsonNode negotiateOutbox(String negId) throws IOException, InterruptedException {
        return getJson("/internal/negotiate/outbox/"
                + java.net.URLEncoder.encode(negId, StandardCharsets.UTF_8), 8);
    }

    /** 结果已经落库，清掉 outbox。 */
    public JsonNode clearOutbox(Object body) throws IOException, InterruptedException {
        return postJson("/internal/negotiate/outbox/clear", body);
    }

    /** 丢一个 step 任务进队列，立刻返回 job_id。 */
    public JsonNode startStepJob(Object body) throws IOException, InterruptedException {
        return postJson("/internal/jobs/step", body);
    }

    /** 丢一个 finalize 任务进队列。 */
    public JsonNode startFinalizeJob(Object body) throws IOException, InterruptedException {
        return postJson("/internal/jobs/finalize", body);
    }

    /** 丢一个敏感度扫描（P6）任务进队列。一条底线约 15–25 秒。 */
    public JsonNode startSensitivityJob(Object body) throws IOException, InterruptedException {
        return postJson("/internal/jobs/sensitivity", body);
    }

    /** 任务状态（queued / running / done / interrupted / error）。 */
    public JsonNode jobStatus(String jobId) throws IOException, InterruptedException {
        return getJson("/internal/jobs/"
                + java.net.URLEncoder.encode(jobId, StandardCharsets.UTF_8), 8);
    }

    /** 对话结束，出推荐方案。 */
    public JsonNode negotiateFinalize(Object body) throws IOException, InterruptedException {
        return postJson("/internal/negotiate/finalize", body);
    }

    /** 看完预演，把方案往某个方向调。 */
    public JsonNode negotiateRevise(Object body) throws IOException, InterruptedException {
        return postJson("/internal/negotiate/revise", body);
    }

    /** 起草几份倾向不同的初始方案。约 20 秒。 */
    public JsonNode planOptions(Object body) throws IOException, InterruptedException {
        return postJson("/internal/plan-options", body);
    }

    /** 给方案做体检。**不调模型**，纯规则。 */
    public JsonNode planCheck(Object body) throws IOException, InterruptedException {
        return postJson("/internal/plan-check", body);
    }

    /** 人设检查：底线写得太模糊时提醒。**不调模型**，纯规则。 */
    public JsonNode personaCheck(Object body) throws IOException, InterruptedException {
        return postJson("/internal/persona-check", body);
    }

    /** 从一段描述里整理出案子（结构化抽取）。**调模型**。 */
    public JsonNode caseDraft(Object body) throws IOException, InterruptedException {
        return postJson("/internal/case-draft", body);
    }

    /** 给写模糊的底线补一个具体数字。**调模型**，约 3 秒，只在用户点了才调。 */
    public JsonNode suggestBottomLine(Object body) throws IOException, InterruptedException {
        return postJson("/internal/suggest-bottom-line", body);
    }

    /** 查法条和类案。**不调模型**，纯 BM25，毫秒级。 */
    public JsonNode lawSearch(Object body) throws IOException, InterruptedException {
        return postJson("/internal/law-search", body);
    }

    private JsonNode getJson(String path, int timeoutSeconds) throws IOException, InterruptedException {
        HttpRequest req = HttpRequest.newBuilder(URI.create(baseUrl + path))
                .timeout(Duration.ofSeconds(timeoutSeconds))
                .GET()
                .build();
        HttpResponse<String> resp = http.send(req, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        if (resp.statusCode() / 100 != 2) {
            throw new IOException("Python 调用失败（HTTP " + resp.statusCode() + "）：" + resp.body());
        }
        return mapper.readTree(resp.body());
    }

    private JsonNode postJson(String path, Object body) throws IOException, InterruptedException {
        HttpRequest req = HttpRequest.newBuilder(URI.create(baseUrl + path))
                .header("Content-Type", "application/json; charset=utf-8")
                .timeout(Duration.ofSeconds(timeoutSeconds))
                .POST(HttpRequest.BodyPublishers.ofString(
                        mapper.writeValueAsString(body), StandardCharsets.UTF_8))
                .build();
        HttpResponse<String> resp = http.send(req, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        if (resp.statusCode() / 100 != 2) {
            throw new IOException("Python 调用失败（HTTP " + resp.statusCode() + "）：" + resp.body());
        }
        return mapper.readTree(resp.body());
    }

    /**
     * 跑预演。每收到一行就回调一次，最后一行是 {@code {"type":"done"}} 或 {@code {"type":"error"}}。
     *
     * <p>调用方负责在回调里更新 run 状态 —— 这里只管转发。
     */
    public void streamSimulate(Object body, Consumer<JsonNode> onEvent)
            throws IOException, InterruptedException {
        streamNdjson("/internal/simulate", body, onEvent, "预演");
    }

    /**
     * 跑一轮对抗预演，边生成边收。
     *
     * <p>事件：{@code delta}（目前为止的整句话，不是增量）/ {@code turn} / {@code error}。
     * 调用方必须**只把 `turn` 当作结果** —— {@code delta} 是模型正在写什么，
     * 没经过格式校验，也没过让步核对。
     */
    public void streamNegotiateStep(Object body, Consumer<JsonNode> onEvent)
            throws IOException, InterruptedException {
        streamNdjson("/internal/negotiate/step-stream", body, onEvent, "预演下一轮");
    }

    /**
     * 起草候选方案，写完一份收一份。
     *
     * <p>事件：{@code writing}（开始写第 n 份）/ {@code option}（第 n 份写完了）/
     * {@code done}（全部完成，同 {@code planOptions} 的返回）/ {@code error}。
     */
    public void streamPlanOptions(Object body, Consumer<JsonNode> onEvent)
            throws IOException, InterruptedException {
        streamNdjson("/internal/plan-options-stream", body, onEvent, "起草方案");
    }

    /**
     * 问助手一句话，边生成边收。
     *
     * <p>事件：{@code delta}（增量文字）/ {@code done}（回答 + 条文 + 警告）/ {@code error}。
     */
    public void streamAssistant(Object body, Consumer<JsonNode> onEvent)
            throws IOException, InterruptedException {
        streamNdjson("/internal/assistant/chat", body, onEvent, "助手回答");
    }

    /** NDJSON 转发。两个流式接口只有路径不同，逻辑放一处，免得改一处漏一处。 */
    private void streamNdjson(String path, Object body, Consumer<JsonNode> onEvent,
                              String what) throws IOException, InterruptedException {
        String payload = mapper.writeValueAsString(body);
        // 之前出了个 "请求体为空" 的 422，查了半天 —— 日志先记下来
        log.info("发往 Python 的{}请求：{} 字节，开头 {}", what, payload.length(),
                payload.length() > 120 ? payload.substring(0, 120) : payload);
        HttpRequest req = HttpRequest.newBuilder(URI.create(baseUrl + path))
                .header("Content-Type", "application/json; charset=utf-8")
                .header("Accept", "application/x-ndjson")
                .timeout(Duration.ofSeconds(timeoutSeconds))
                .POST(HttpRequest.BodyPublishers.ofString(payload, StandardCharsets.UTF_8))
                .build();
        HttpResponse<java.util.stream.Stream<String>> resp =
                http.send(req, HttpResponse.BodyHandlers.ofLines());
        if (resp.statusCode() / 100 != 2) {
            // 把 Python 的返回体一起带出来 —— 只说 "HTTP 422" 没法查
            String detail = resp.body().collect(java.util.stream.Collectors.joining("\n"));
            throw new IOException("Python " + what + "失败（HTTP " + resp.statusCode() + "）：" + detail);
        }
        resp.body().forEach(line -> {
            if (line == null || line.isBlank()) {
                return;
            }
            try {
                onEvent.accept(mapper.readTree(line));
            } catch (Exception e) {
                log.warn("跳过一行无法解析的流数据：{}", line, e);
            }
        });
    }
}
