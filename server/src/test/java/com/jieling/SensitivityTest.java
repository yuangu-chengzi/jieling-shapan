package com.jieling;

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
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * 敏感度扫描（P6）：Java 这边只负责「丢任务、存结果、刷新还能看」。
 *
 * <p>验的是账：注册的 job id 在 GET 里看得见；done 之后结果落进
 * {@code sensitivityJson}，且**不碰**这一场的对话和推荐方案。
 */
@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:h2:mem:jieling-sens;MODE=MySQL;DB_CLOSE_DELAY=-1;DATABASE_TO_LOWER=TRUE"
})
@AutoConfigureMockMvc
class SensitivityTest {

    private static final String RESULT = """
            {"kind": "sensitivity", "party": "乙方", "rounds": 2,
             "values": ["最多赔 1800 元", "最多赔 3000 元"],
             "changed": true, "complete": true,
             "issues": [{"issue": "赔偿金额", "sequence": ["有", "没有"],
                         "changed": true, "flip_at": "最多赔 3000 元"}],
             "flips": [{"issue": "赔偿金额", "sequence": ["有", "没有"],
                        "changed": true, "flip_at": "最多赔 3000 元"}],
             "runs": []}
            """;

    @Autowired
    private MockMvc mvc;

    @Autowired
    private ObjectMapper mapper;

    @MockitoBean
    private PythonClient python;

    private String newNegotiation() throws Exception {
        String caseBody = """
                {"title": "扫描测试", "summary": "漏水",
                 "parties": [
                   {"role": "甲方", "name": "甲", "bottom_line": "低于一千不接受"},
                   {"role": "乙方", "name": "乙", "bottom_line": "最多赔两千"}
                 ]}
                """;
        String caseRes = mvc.perform(post("/api/cases")
                        .contentType(MediaType.APPLICATION_JSON).content(caseBody))
                .andExpect(status().isCreated())
                .andReturn().getResponse().getContentAsString();
        String caseId = mapper.readTree(caseRes).get("case_id").asText();

        String negBody = "{\"case_id\": \"" + caseId + "\", \"max_rounds\": 4,"
                + " \"plan\": [{\"clause_id\": \"1\", \"text\": \"乙方修复漏水\"}]}";
        String negRes = mvc.perform(post("/api/negotiations")
                        .contentType(MediaType.APPLICATION_JSON).content(negBody))
                .andExpect(status().isCreated())
                .andReturn().getResponse().getContentAsString();
        return mapper.readTree(negRes).get("neg_id").asText();
    }

    @Test
    @DisplayName("开扫描 → job id 落库；done 后结果存进 sensitivity，不碰 turns")
    void scanJobIsRecordedAndStored() throws Exception {
        String negId = newNegotiation();
        when(python.startSensitivityJob(any())).thenReturn(mapper.readTree(
                "{\"job_id\": \"j_sens1\", \"party\": \"乙方\", \"rounds\": 2,"
                        + " \"values\": [\"最多赔 1800 元\", \"最多赔 3000 元\"]}"));
        when(python.jobStatus(eq("j_sens1"))).thenReturn(mapper.readTree(
                "{\"job_id\": \"j_sens1\", \"status\": \"done\","
                        + " \"kind\": \"sensitivity\", \"neg_id\": \"" + negId + "\","
                        + " \"result\": " + RESULT + "}"));

        String body = """
                {"party": "乙方",
                 "values": ["最多赔 1800 元", "最多赔 3000 元", "最多赔 1800 元"]}
                """;
        mvc.perform(post("/api/negotiations/" + negId + "/sensitivity")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.job_id").value("j_sens1"))
                // 重复的底线被去重，两条还能比
                .andExpect(jsonPath("$.values.length()").value(2));

        mvc.perform(get("/api/negotiations/" + negId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.sensitivity_job_id").value("j_sens1"))
                .andExpect(jsonPath("$.turns.length()").value(0));

        mvc.perform(get("/api/negotiation-jobs/j_sens1"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("done"))
                .andExpect(jsonPath("$.kind").value("sensitivity"))
                .andExpect(jsonPath("$.result.changed").value(true))
                .andExpect(jsonPath("$.negotiation.sensitivity.flips[0].issue")
                        .value("赔偿金额"));

        mvc.perform(get("/api/negotiations/" + negId))
                .andExpect(status().isOk())
                // 结果落库后不在跑——job id 清掉，结果留着
                .andExpect(jsonPath("$.sensitivity_job_id").doesNotExist())
                .andExpect(jsonPath("$.sensitivity.changed").value(true))
                .andExpect(jsonPath("$.turns.length()").value(0))
                .andExpect(jsonPath("$.recommendation").doesNotExist());
    }

    @Test
    @DisplayName("任务过期（404）：清掉登记的 job id，返回可读的错误")
    void expiredJobIsCleared() throws Exception {
        String negId = newNegotiation();
        when(python.startSensitivityJob(any())).thenReturn(mapper.readTree(
                "{\"job_id\": \"j_exp1\", \"party\": \"乙方\", \"rounds\": 2,"
                        + " \"values\": [\"一千\", \"两千\"]}"));
        mvc.perform(post("/api/negotiations/" + negId + "/sensitivity")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"party\": \"乙方\", \"values\": [\"一千\", \"两千\"]}"))
                .andExpect(status().isOk());

        when(python.jobStatus(eq("j_exp1"))).thenThrow(new com.jieling.client.PythonHttpException(
                404, "Python 调用失败（HTTP 404）：{\"detail\": {\"error\": {\"code\": \"no_job\"}}}"));

        mvc.perform(get("/api/negotiation-jobs/j_exp1"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("error"))
                .andExpect(jsonPath("$.message")
                        .value(org.hamcrest.Matchers.containsString("过期")));

        // 不让界面一直显示「正在跑」—— id 必须清掉
        mvc.perform(get("/api/negotiations/" + negId))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.sensitivity_job_id").doesNotExist());
    }

    @Test
    @DisplayName("同一场已有扫描在跑：再点一次返回同一个 job_id，不再入队")
    void startIsIdempotentWhileRunning() throws Exception {
        String negId = newNegotiation();
        when(python.startSensitivityJob(any())).thenReturn(mapper.readTree(
                "{\"job_id\": \"j_once\", \"party\": \"乙方\", \"rounds\": 2,"
                        + " \"values\": [\"一千\", \"两千\"]}"));
        when(python.jobStatus(eq("j_once"))).thenReturn(mapper.readTree(
                "{\"job_id\": \"j_once\", \"status\": \"running\","
                        + " \"kind\": \"sensitivity\", \"neg_id\": \"" + negId + "\"}"));
        String body = "{\"party\": \"乙方\", \"values\": [\"一千\", \"两千\"]}";

        mvc.perform(post("/api/negotiations/" + negId + "/sensitivity")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.job_id").value("j_once"))
                .andExpect(jsonPath("$.reused").doesNotExist());

        mvc.perform(post("/api/negotiations/" + negId + "/sensitivity")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.job_id").value("j_once"))
                .andExpect(jsonPath("$.reused").value(true));

        // 第二次没有再入队 —— 模型调用不会翻倍
        org.mockito.Mockito.verify(python, org.mockito.Mockito.times(1))
                .startSensitivityJob(any());
    }

    @Test
    @DisplayName("上一次扫描已经结束：允许开新扫描")
    void finishedJobAllowsNewScan() throws Exception {
        String negId = newNegotiation();
        when(python.startSensitivityJob(any())).thenReturn(mapper.readTree(
                "{\"job_id\": \"j_old\", \"party\": \"乙方\", \"rounds\": 2,"
                        + " \"values\": [\"一千\", \"两千\"]}"));
        String body = "{\"party\": \"乙方\", \"values\": [\"一千\", \"两千\"]}";
        mvc.perform(post("/api/negotiations/" + negId + "/sensitivity")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(jsonPath("$.job_id").value("j_old"));

        when(python.jobStatus(eq("j_old"))).thenReturn(mapper.readTree(
                "{\"job_id\": \"j_old\", \"status\": \"done\","
                        + " \"kind\": \"sensitivity\", \"neg_id\": \"" + negId + "\","
                        + " \"result\": " + RESULT + "}"));
        when(python.startSensitivityJob(any())).thenReturn(mapper.readTree(
                "{\"job_id\": \"j_new\", \"party\": \"乙方\", \"rounds\": 2,"
                        + " \"values\": [\"一千\", \"两千\"]}"));

        mvc.perform(post("/api/negotiations/" + negId + "/sensitivity")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.job_id").value("j_new"))
                .andExpect(jsonPath("$.reused").doesNotExist());

        org.mockito.Mockito.verify(python, org.mockito.Mockito.times(2))
                .startSensitivityJob(any());
    }

    @Test
    @DisplayName("只有一条底线 / 不存在的当事人 → 400，不是 500")
    void validation() throws Exception {
        String negId = newNegotiation();
        mvc.perform(post("/api/negotiations/" + negId + "/sensitivity")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"party\": \"乙方\", \"values\": [\"最多赔两千\"]}"))
                .andExpect(status().isBadRequest());

        mvc.perform(post("/api/negotiations/" + negId + "/sensitivity")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"party\": \"丙方\","
                                + " \"values\": [\"一千\", \"两千\"]}"))
                .andExpect(status().isBadRequest());
    }
}
