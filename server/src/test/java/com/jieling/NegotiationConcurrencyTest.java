package com.jieling;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.jieling.client.PythonClient;
import com.jieling.domain.NegotiationEntity;
import com.jieling.repo.NegotiationRepo;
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
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * 同步写的并发保护：模型调用期间别的写入把对话改长了，结果必须丢弃，不能硬写。
 *
 * <p>这里不真起两个线程 —— 在 mock 的 `negotiateStep` 里直接改库，
 * 精确模拟「另一个实例先提交」的时序。
 */
@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:h2:mem:jieling-concurrency;MODE=MySQL;DB_CLOSE_DELAY=-1;DATABASE_TO_LOWER=TRUE"
})
@AutoConfigureMockMvc
class NegotiationConcurrencyTest {

    @Autowired
    private MockMvc mvc;

    @Autowired
    private ObjectMapper mapper;

    @Autowired
    private NegotiationRepo repo;

    @MockitoBean
    private PythonClient python;

    private String createNegotiation() throws Exception {
        String caseBody = """
                {"title": "并发测试", "summary": "漏水",
                 "parties": [
                   {"role": "甲方", "name": "甲", "bottom_line": "不低于一千"},
                   {"role": "乙方", "name": "乙", "bottom_line": "可以赔钱"}
                 ]}
                """;
        String caseRes = mvc.perform(post("/api/cases")
                        .contentType(MediaType.APPLICATION_JSON).content(caseBody))
                .andExpect(status().isCreated())
                .andReturn().getResponse().getContentAsString();
        String caseId = mapper.readTree(caseRes).get("case_id").asText();

        String negBody = "{\"case_id\": \"" + caseId + "\", \"max_rounds\": 3,"
                + " \"plan\": [{\"clause_id\": \"1\", \"text\": \"乙方赔偿两千\"}]}";
        String negRes = mvc.perform(post("/api/negotiations")
                        .contentType(MediaType.APPLICATION_JSON).content(negBody))
                .andExpect(status().isCreated())
                .andReturn().getResponse().getContentAsString();
        return mapper.readTree(negRes).get("neg_id").asText();
    }

    @Test
    @DisplayName("模型调用期间对话被别的写入改长 → 409，不覆盖")
    void writeDuringModelCallIsRejected() throws Exception {
        String negId = createNegotiation();
        when(python.personaCheck(any())).thenReturn(mapper.readTree("{}"));
        when(python.negotiateStep(any())).thenAnswer(inv -> {
            // 模拟另一个实例：模型还在跑，它先提交了一句
            NegotiationEntity other = repo.findById(negId).orElseThrow();
            other.setTurnsJson("[{\"round_no\":1,\"speaker\":\"甲方\",\"speech\":\"别的一句\"}]");
            repo.save(other);
            return mapper.readTree("""
                    {"interrupted": false, "done": false, "warnings": [],
                     "turn": {"round_no": 1, "speaker": "甲方", "speech": "这一句"},
                     "turn_index": 1}
                    """);
        });

        mvc.perform(post("/api/negotiations/" + negId + "/step"))
                .andExpect(status().isConflict());

        // 先提交的那一句还在，没有被这次结果覆盖
        NegotiationEntity after = repo.findById(negId).orElseThrow();
        org.junit.jupiter.api.Assertions.assertEquals(1,
                mapper.readTree(after.getTurnsJson()).size());
        org.junit.jupiter.api.Assertions.assertEquals("别的一句",
                mapper.readTree(after.getTurnsJson()).get(0).get("speech").asText());
    }
}
