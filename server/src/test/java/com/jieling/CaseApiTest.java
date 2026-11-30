package com.jieling;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

import java.nio.charset.StandardCharsets;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/**
 * 案子这条主线的接口测试：建 → 读 → 改 → 删。
 *
 * <p>为什么先补这条：Java 是**唯一写者**，而这个说法在此之前
 * **一条测试都没有**（{@code src/test} 目录都不存在），Python 那边有 104 条。
 * 架构主张必须能被别人跑一遍验证，不能只写在 README 里。
 *
 * <p>用内存库，不碰 {@code server/data/} —— dev profile 现在是文件库了，
 * 测试要是连上去，跑一次就把演示数据改了。
 */
@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:h2:mem:jieling-test;MODE=MySQL;DB_CLOSE_DELAY=-1;DATABASE_TO_LOWER=TRUE"
})
@AutoConfigureMockMvc
class CaseApiTest {

    private static final String TWO_PARTIES = """
            "parties": [
              {"role": "甲方", "name": "张三", "position": "业主",
               "bottom_line": "低于 1000 不接受"},
              {"role": "乙方", "name": "李四", "position": "业主",
               "bottom_line": "最多赔 500"}
            ]
            """;

    @Autowired
    private MockMvc mvc;

    @Autowired
    private ObjectMapper mapper;

    private String createCase(String title) throws Exception {
        String body = "{\"title\": \"" + title + "\", \"summary\": \"测试用\", " + TWO_PARTIES + "}";
        String res = mvc.perform(post("/api/cases")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.case_id").exists())
                .andReturn().getResponse().getContentAsString(StandardCharsets.UTF_8);
        return mapper.readTree(res).get("case_id").asText();
    }

    @Test
    @DisplayName("建 → 读 → 改 → 删，走完一遍")
    void createReadPatchDelete() throws Exception {
        String id = createCase("接口测试-案子");

        mvc.perform(get("/api/cases/" + id))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.title").value("接口测试-案子"))
                .andExpect(jsonPath("$.parties.length()").value(2))
                .andExpect(jsonPath("$.parties[0].bottom_line").value("低于 1000 不接受"))
                .andExpect(jsonPath("$.plans.length()").value(0));

        mvc.perform(patch("/api/cases/" + id)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"title\": \"改过的标题\"}"))
                .andExpect(status().isOk());

        mvc.perform(get("/api/cases/" + id))
                .andExpect(jsonPath("$.title").value("改过的标题"));

        mvc.perform(delete("/api/cases/" + id))
                .andExpect(status().isNoContent());

        mvc.perform(get("/api/cases/" + id))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.error.code").value("not_found"));
    }

    @Test
    @DisplayName("只有一方当事人的案子建不出来")
    void rejectsSingleParty() throws Exception {
        String body = """
                {"title": "只有一方", "parties": [{"role": "甲方", "name": "张三"}]}
                """;
        mvc.perform(post("/api/cases")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error.code").value("invalid_argument"));
    }

    @Test
    @DisplayName("三方当事人的案子建不出来（编排层只支持两方）")
    void rejectsThreeParties() throws Exception {
        String body = """
                {"title": "三方测试", "parties": [
                  {"role": "甲方", "name": "甲"},
                  {"role": "乙方", "name": "乙"},
                  {"role": "丙方", "name": "丙"}
                ]}
                """;
        mvc.perform(post("/api/cases")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error.code").value("invalid_argument"));
    }

    @Test
    @DisplayName("标题空着也建不出来")
    void rejectsBlankTitle() throws Exception {
        String body = "{\"title\": \"  \", " + TWO_PARTIES + "}";
        mvc.perform(post("/api/cases")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isBadRequest());
    }

    @Test
    @DisplayName("不存在的案子给 404，不是 500")
    void missingCaseIs404() throws Exception {
        mvc.perform(get("/api/cases/c_不存在"))
                .andExpect(status().isNotFound());
    }
}
