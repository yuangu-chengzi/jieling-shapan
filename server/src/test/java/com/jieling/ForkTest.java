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
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * 分叉实验（P5）：两支从同一条历史出发，只改人设。
 *
 * <p>验的是 Java 的账：前 N 句两支**逐字相同**、人设不同、血缘字段对。
 */
@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:h2:mem:jieling-fork;MODE=MySQL;DB_CLOSE_DELAY=-1;DATABASE_TO_LOWER=TRUE"
})
@AutoConfigureMockMvc
class ForkTest {

    private static final String TURN = """
            {"round_no": 1, "speaker": "甲方", "speech": "先谈钱。",
             "position": "要赔", "acceptable_if": "还不能", "conceded": "无",
             "probing": "对方出多少", "concession_source": "没让",
             "concession_trigger": "", "concession_risk": ""}
            """;

    @Autowired
    private MockMvc mvc;

    @Autowired
    private ObjectMapper mapper;

    @MockitoBean
    private PythonClient python;

    /** 建案子 → 开一场 → 跑一句，返回 negId。 */
    private String oneTurnNegotiation() throws Exception {
        String caseBody = """
                {"title": "分叉测试", "summary": "漏水",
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
        String negId = mapper.readTree(negRes).get("neg_id").asText();

        when(python.negotiateStep(any())).thenReturn(mapper.readTree(
                "{\"turn\": " + TURN + ", \"done\": false, \"warnings\": []}"));
        mvc.perform(post("/api/negotiations/" + negId + "/step"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.turns.length()").value(1));
        return negId;
    }

    @Test
    @DisplayName("分两支：前 N 句同、人设不同、血缘对")
    void forkKeepsSharedHistory() throws Exception {
        String negId = oneTurnNegotiation();
        String body = """
                {"at_turn": 1, "max_rounds": 4, "variants": [
                  {"label": "底线 2000", "role": "乙方", "bottom_line": "最多赔两千",
                   "position": "强硬，不接话"},
                  {"label": "底线 3000", "role": "乙方", "bottom_line": "最多赔三千",
                   "position": "愿意先听对方说"}
                ]}
                """;
        String res = mvc.perform(post("/api/negotiations/" + negId + "/forks")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.forks.length()").value(2))
                .andExpect(jsonPath("$.forks[0].parent_neg_id").value(negId))
                .andExpect(jsonPath("$.forks[0].fork_at").value(1))
                .andExpect(jsonPath("$.forks[0].branch_label").value("底线 2000"))
                .andExpect(jsonPath("$.forks[0].turns.length()").value(1))
                .andExpect(jsonPath("$.forks[0].turns[0].speech").value("先谈钱。"))
                .andExpect(jsonPath("$.forks[0].personas.乙方.bottom_line").value("最多赔两千"))
                .andExpect(jsonPath("$.forks[0].personas.乙方.position").value("强硬，不接话"))
                .andExpect(jsonPath("$.forks[1].personas.乙方.bottom_line").value("最多赔三千"))
                .andExpect(jsonPath("$.forks[1].personas.乙方.position").value("愿意先听对方说"))
                .andReturn().getResponse().getContentAsString();

        String child2 = mapper.readTree(res).get("forks").get(1).get("neg_id").asText();

        // 两支是普通预演 —— 已有接口能接着跑
        mvc.perform(get("/api/negotiations/" + child2))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.parent_neg_id").value(negId))
                .andExpect(jsonPath("$.turns.length()").value(1));

        mvc.perform(get("/api/negotiations/" + negId + "/forks"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.forks.length()").value(2));
    }

    @Test
    @DisplayName("分叉点越界给 400，不是 500")
    void forkPointOutOfRange() throws Exception {
        String negId = oneTurnNegotiation();
        String body = """
                {"at_turn": 99, "variants": [
                  {"label": "A", "role": "乙方", "bottom_line": "两千"},
                  {"label": "B", "role": "乙方", "bottom_line": "三千"}
                ]}
                """;
        mvc.perform(post("/api/negotiations/" + negId + "/forks")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isBadRequest());
    }
}
