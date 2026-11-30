package com.jieling;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.jieling.client.PythonClient;
import com.jieling.domain.NegotiationEntity;
import com.jieling.dto.Dtos;
import com.jieling.repo.NegotiationRepo;
import com.jieling.service.AssistantService;
import com.jieling.service.CaseService;
import com.jieling.service.NegotiationService;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Consumer;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doAnswer;

/**
 * 助手的上下文：**起点方案和推荐方案必须分开给**。
 *
 * <p>2026-11-30 用户实测：跑完预演出了推荐方案，问助手「这个推荐方案有什么问题」，
 * 助手拿本轮预演谈的方案冒充推荐方案，还说自己看得到。根因在
 * {@link AssistantService}：它只把最近一场的 `planJson` 给了模型，
 * 没有给 `recommendationJson`。
 */
@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:h2:mem:jieling-assistant;MODE=MySQL;DB_CLOSE_DELAY=-1;DATABASE_TO_LOWER=TRUE"
})
class AssistantContextTest {

    private static final String RECOMMENDATION = """
            {"plan": [{"clause_id": "1", "text": "推荐条款：乙方赔偿一千八"}],
             "why": "第 2 轮乙方松口",
             "zopa": [],
             "unresolved": ["道歉"],
             "next_move": "先确认金额",
             "caution": [{"kind": "要先确认", "message": "第1条碰到乙方底线"}]}
            """;

    @Autowired
    private CaseService cases;

    @Autowired
    private NegotiationService negotiations;

    @Autowired
    private NegotiationRepo negotiationRepo;

    @Autowired
    private AssistantService assistant;

    @Autowired
    private ObjectMapper mapper;

    @MockitoBean
    private PythonClient python;

    @Test
    @DisplayName("推荐方案单独给助手：不能拿本轮预演谈的方案冒充")
    void recommendationIsSeparateFromNegotiatedPlan() throws Exception {
        String caseId = cases.create(new Dtos.CaseCreate(
                "助手上下文测试", "楼上漏水",
                List.of(new Dtos.Party("甲方", "甲", "要求赔", "低于一千不接受", List.of(), ""),
                        new Dtos.Party("乙方", "乙", "愿修", "最多赔两千", List.of(), ""))));

        Map<String, Object> created = negotiations.create(
                caseId, null, List.of(new Dtos.Clause("1", "本场谈的条款：赔偿两千")), 4);
        String negId = String.valueOf(created.get("neg_id"));

        NegotiationEntity e = negotiationRepo.findById(negId).orElseThrow();
        e.setRecommendationJson(RECOMMENDATION);
        e.setStatus("done");
        negotiationRepo.save(e);

        String sessionId = String.valueOf(
                assistant.startSession(caseId).get("session_id"));

        AtomicReference<Object> captured = new AtomicReference<>();
        doAnswer(invocation -> {
            captured.set(invocation.getArgument(0));
            @SuppressWarnings("unchecked")
            Consumer<com.fasterxml.jackson.databind.JsonNode> onEvent =
                    invocation.getArgument(1);
            onEvent.accept(mapper.readTree(
                    "{\"type\":\"done\",\"reply\":\"好\",\"sources\":[],\"warnings\":[]}"));
            return null;
        }).when(python).streamAssistant(any(), any());

        assistant.chatStream(sessionId, "这个推荐方案有什么问题", negId, ev -> { });

        @SuppressWarnings("unchecked")
        Map<String, Object> payload = (Map<String, Object>) captured.get();
        assertTrue(payload.get("stage").toString().contains("推荐方案"),
                "stage 要说明已经出了推荐方案");

        @SuppressWarnings("unchecked")
        List<Map<String, Object>> plan = (List<Map<String, Object>>) payload.get("plan");
        assertEquals("本场谈的条款：赔偿两千", plan.get(0).get("text"),
                "plan 必须是本轮预演谈的起点方案");

        @SuppressWarnings("unchecked")
        Map<String, Object> rec = (Map<String, Object>) payload.get("recommendation");
        assertFalse(rec.isEmpty(), "推荐方案不能是空的");
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> recPlan = (List<Map<String, Object>>) rec.get("plan");
        assertEquals("推荐条款：乙方赔偿一千八", recPlan.get(0).get("text"),
                "recommendation.plan 必须是分析师出的新方案");
        assertEquals("第 2 轮乙方松口", rec.get("why"));

        @SuppressWarnings("unchecked")
        List<Map<String, Object>> caution = (List<Map<String, Object>>) rec.get("caution");
        assertEquals("得先问清楚", caution.get(0).get("kind"));
    }
}
