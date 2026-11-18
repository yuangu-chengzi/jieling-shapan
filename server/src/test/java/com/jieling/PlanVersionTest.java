package com.jieling;

import com.jieling.dto.Dtos;
import com.jieling.repo.PlanRepo;
import com.jieling.service.CaseService;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * 方案版本号，以及删案子时的连带清理。
 *
 * <p>这两条是「方案闭环」和「Java 是唯一写者」的落点：
 * 版本号乱一次，历次预演就并排对比不了；删案子漏删子表，库里的孤儿记录
 * 会在下次同名案子出现时冒出来。
 *
 * <p>重点在第二条断言：**手工存版本**和**AI 调整出来的版本**
 * 必须走同一套编号规则（{@code createPlanEntity}）——
 * 两边各写一份，迟早撞号。这不是假设，是代码注释里写着的理由。
 */
@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:h2:mem:jieling-test;MODE=MySQL;DB_CLOSE_DELAY=-1;DATABASE_TO_LOWER=TRUE"
})
class PlanVersionTest {

    @Autowired
    private CaseService service;

    @Autowired
    private PlanRepo plans;

    private static List<Dtos.Party> twoParties() {
        return List.of(
                new Dtos.Party("甲方", "张三", "业主", "低于 1000 不接受", List.of(), ""),
                new Dtos.Party("乙方", "李四", "业主", "最多赔 500", List.of(), ""));
    }

    @Test
    @DisplayName("版本号 1、2、3 递增，且手工/AI 两条路径共用编号")
    void versionsIncrementOnOneCounter() {
        String id = service.create(new Dtos.CaseCreate("版本测试", "", twoParties()));

        List<Dtos.Clause> clauses = List.of(new Dtos.Clause("1", "乙方向甲方支付 800 元。"));
        Map<String, Object> v1 = service.createPlan(id, new Dtos.PlanCreate(clauses, "手工写"));
        assertThat(v1.get("version")).isEqualTo(1);

        Map<String, Object> v2 = service.createPlan(id, new Dtos.PlanCreate(clauses, "调过一版"));
        assertThat(v2.get("version")).isEqualTo(2);

        // 这条是预演结束后「按结果调方案」走的路 —— 必须接着 3，不能从头数
        service.createPlanEntity(id, clauses, "AI 调整");
        assertThat(plans.findByCaseIdOrderByVersionAsc(id))
                .extracting(p -> p.getVersion())
                .containsExactly(1, 2, 3);
    }

    @Test
    @DisplayName("删案子会把它的方案版本一起删掉")
    void deleteCaseRemovesPlans() {
        String id = service.create(new Dtos.CaseCreate("连带删除测试", "", twoParties()));
        service.createPlan(id, new Dtos.PlanCreate(
                List.of(new Dtos.Clause("1", "甲方向乙方道歉。")), ""));
        assertThat(plans.findByCaseIdOrderByVersionAsc(id)).hasSize(1);

        assertThat(service.delete(id)).isTrue();

        assertThat(plans.findByCaseIdOrderByVersionAsc(id)).isEmpty();
        assertThat(service.entity(id)).isEmpty();
    }

    @Test
    @DisplayName("删不存在的案子返回 false，不抛异常")
    void deleteMissingCaseIsFalse() {
        assertThat(service.delete("c_不存在")).isFalse();
    }
}
