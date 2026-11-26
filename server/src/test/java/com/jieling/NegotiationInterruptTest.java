package com.jieling;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.jieling.client.PythonClient;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * 越界让步的拦停与恢复（P2）。
 *
 * <p>Python 用 Mock 替掉：这里要验的是**Java 的账** ——
 * 被拦下的那一句不能先落进 turnsJson；接受之后才落；刷新页面卡片还在。
 */
@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:h2:mem:jieling-interrupt;MODE=MySQL;DB_CLOSE_DELAY=-1;DATABASE_TO_LOWER=TRUE"
})
@AutoConfigureMockMvc
class NegotiationInterruptTest {

    private static final String TURN = """
            {"round_no": 2, "speaker": "乙方", "speech": "行吧，那我道个歉。",
             "position": "愿意道歉", "acceptable_if": "对方别再提赔偿",
             "conceded": "口头道歉", "probing": "对方还要什么",
             "concession_source": "没让", "concession_trigger": "",
             "concession_risk": ""}
            """;

    @Autowired
    private MockMvc mvc;

    @Autowired
    private ObjectMapper mapper;

    @MockitoBean
    private PythonClient python;

    private String createNegotiation() throws Exception {
        String caseBody = """
                {"title": "拦停测试", "summary": "楼上漏水",
                 "parties": [
                   {"role": "甲方", "name": "甲", "bottom_line": "低于一千不接受"},
                   {"role": "乙方", "name": "乙", "bottom_line": "绝不道歉"}
                 ]}
                """;
        String caseRes = mvc.perform(post("/api/cases")
                        .contentType(MediaType.APPLICATION_JSON).content(caseBody))
                .andExpect(status().isCreated())
                .andReturn().getResponse().getContentAsString();
        String caseId = mapper.readTree(caseRes).get("case_id").asText();

        String negBody = "{\"case_id\": \"" + caseId + "\", \"max_rounds\": 3,"
                + " \"plan\": [{\"clause_id\": \"1\", \"text\": \"乙方书面道歉并修复漏水\"}]}";
        String negRes = mvc.perform(post("/api/negotiations")
                        .contentType(MediaType.APPLICATION_JSON).content(negBody))
                .andExpect(status().isCreated())
                .andReturn().getResponse().getContentAsString();
        return mapper.readTree(negRes).get("neg_id").asText();
    }

    private void stubInterrupted() throws Exception {
        when(python.personaCheck(any())).thenReturn(mapper.readTree("{}"));
        JsonNode pending = mapper.readTree("""
                {"interrupted": true, "turn": null, "done": false, "warnings": ["越界了"],
                 "pending": {"resume_token": "tok-1", "reason": "越界让步",
                             "topic": "道歉", "speaker": "乙方", "conceded": "口头道歉",
                             "turn": %s}}
                """.formatted(TURN));
        when(python.negotiateStep(any())).thenReturn(pending);
    }

    @Test
    @DisplayName("被拦下的那一句不进 turns，刷新后 pending 还在")
    void interruptedTurnIsNotStored() throws Exception {
        String negId = createNegotiation();
        stubInterrupted();

        mvc.perform(post("/api/negotiations/" + negId + "/step"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.turns.length()").value(0))
                .andExpect(jsonPath("$.pending.topic").value("道歉"))
                .andExpect(jsonPath("$.pending.turn.speech").value("行吧，那我道个歉。"));

        // 刷新页面 = 重新 GET，卡片必须还在（不是只活在 Python 内存里）
        mvc.perform(get("/api/negotiations/" + negId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.pending.topic").value("道歉"));
    }

    @Test
    @DisplayName("接受风险 → 这一句落库，pending 清掉")
    void acceptStoresTurn() throws Exception {
        String negId = createNegotiation();
        stubInterrupted();
        mvc.perform(post("/api/negotiations/" + negId + "/step"))
                .andExpect(status().isOk());

        when(python.negotiateResume(any())).thenReturn(mapper.readTree(
                "{\"interrupted\": false, \"turn\": " + TURN + ", \"done\": false, \"warnings\": []}"));

        mvc.perform(post("/api/negotiations/" + negId + "/resume")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"decision\": \"accept\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.turns.length()").value(1))
                .andExpect(jsonPath("$.turns[0].speaker").value("乙方"))
                .andExpect(jsonPath("$.pending").doesNotExist());
    }

    @Test
    @DisplayName("进度代理：把 Python 的 Redis 进度原样给前端")
    void progressProxies() throws Exception {
        String negId = createNegotiation();
        when(python.negotiateProgress(negId)).thenReturn(mapper.readTree(
                "{\"active\": true, \"status\": \"running\", \"speaker\": \"乙方\","
                        + " \"round\": \"2\", \"speech\": \"我还没说完\"}"));

        mvc.perform(get("/api/negotiations/" + negId + "/progress"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.active").value(true))
                .andExpect(jsonPath("$.status").value("running"))
                .andExpect(jsonPath("$.speaker").value("乙方"))
                .andExpect(jsonPath("$.speech").value("我还没说完"));

        mvc.perform(get("/api/negotiations/n_不存在/progress"))
                .andExpect(status().isNotFound());
    }

    @Test
    @DisplayName("Java 重启后：outbox 里没落库的那一句会被接回来（幂等）")
    void recoversOrphanedTurn() throws Exception {
        String negId = createNegotiation();
        when(python.negotiateOutbox(negId)).thenReturn(mapper.readTree(
                "{\"active\": true, \"kind\": \"step\", \"turn_index\": 0,"
                        + " \"outbox_id\": \"ob1\", \"turn\": " + TURN + "}"));
        when(python.clearOutbox(any())).thenReturn(mapper.readTree("{\"cleared\": true}"));

        mvc.perform(get("/api/negotiations/" + negId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.turns.length()").value(1))
                .andExpect(jsonPath("$.turns[0].speech").value("行吧，那我道个歉。"));

        // 再读一次：outbox 还返回同一条，但已经落过 —— 绝不能变成两条
        mvc.perform(get("/api/negotiations/" + negId))
                .andExpect(jsonPath("$.turns.length()").value(1));
    }

    @Test
    @DisplayName("任务队列：job 完成后落库，重复轮询不重复")
    void jobCommitsOnce() throws Exception {
        String negId = createNegotiation();
        when(python.startStepJob(any())).thenReturn(mapper.readTree("{\"job_id\": \"j1\"}"));
        when(python.jobStatus("j1")).thenReturn(mapper.readTree(
                "{\"job_id\": \"j1\", \"status\": \"done\", \"kind\": \"step\","
                        + " \"neg_id\": \"" + negId + "\", \"result\":"
                        + " {\"turn_index\": 0, \"turn\": " + TURN + ", \"outbox_id\": \"\"}}"));

        mvc.perform(post("/api/negotiations/" + negId + "/jobs/step"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.job_id").value("j1"));

        mvc.perform(get("/api/negotiation-jobs/j1"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("done"))
                .andExpect(jsonPath("$.negotiation.turns.length()").value(1));

        // 再轮询一次：同一个 job 不能把这一句落两遍
        mvc.perform(get("/api/negotiation-jobs/j1"))
                .andExpect(jsonPath("$.negotiation.turns.length()").value(1));
    }

    @Test
    @DisplayName("outbox 里的 pending 也能自愈")
    void recoversPending() throws Exception {
        String negId = createNegotiation();
        when(python.negotiateOutbox(negId)).thenReturn(mapper.readTree(
                "{\"active\": true, \"kind\": \"pending\", \"turn_index\": 0,"
                        + " \"outbox_id\": \"ob2\", \"pending\":"
                        + " {\"resume_token\": \"tok\", \"reason\": \"越界让步\","
                        + " \"topic\": \"道歉\", \"speaker\": \"乙方\","
                        + " \"conceded\": \"口头道歉\", \"turn\": " + TURN + "}}"));
        when(python.clearOutbox(any())).thenReturn(mapper.readTree("{\"cleared\": true}"));

        mvc.perform(get("/api/negotiations/" + negId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.pending.topic").value("道歉"))
                .andExpect(jsonPath("$.pending.turn.speech").value("行吧，那我道个歉。"));
    }

    @Test
    @DisplayName("还有一句待决定时，不能出推荐方案")
    void finishBlockedWhilePending() throws Exception {
        String negId = createNegotiation();
        stubInterrupted();
        mvc.perform(post("/api/negotiations/" + negId + "/step"))
                .andExpect(status().isOk());

        mvc.perform(post("/api/negotiations/" + negId + "/finish"))
                .andExpect(status().isBadRequest());
    }
}
