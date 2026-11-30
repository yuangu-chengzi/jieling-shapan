package com.jieling.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * 请求/响应体。
 *
 * <p>字段名用 Java 的 camelCase，但**全局 Jackson 配了 SNAKE_CASE**，
 * 序列化出来就是契约里的 snake_case（caseId → case_id）。
 */
public final class Dtos {

    private Dtos() {}

    /** 一方当事人。bottom_line 是调解员自己的推断，只在本系统内使用。 */
    public record Party(
            String role,
            @NotBlank String name,
            String position,
            String bottomLine,
            List<String> lifeSituation,
            String notes
    ) {}

    public record CaseCreate(
            @NotBlank @Size(max = 80) String title,
            String summary,
            // ⚠️ 编排层目前只支持两方；在接口层就卡住，别等预演第一步才报错
            @NotNull @Size(min = 2, max = 2,
                    message = "对抗预演目前只支持两方当事人") List<Party> parties
    ) {}

    public record CasePatch(String title, String summary,
                            @Size(max = 2, message = "对抗预演目前只支持两方当事人")
                            List<Party> parties) {}

    /** 让模型给某一方的底线补一个具体数字。role 指明补谁。 */
    public record BottomLineAsk(@NotBlank String role) {}

    public record Clause(@NotBlank String clauseId, @NotBlank String text) {}

    public record PlanCreate(
            @NotNull @Size(min = 1, max = 12) List<Clause> clauses,
            String note
    ) {}

    public record Simulate(
            @NotBlank String caseId,
            String planId,
            @NotNull @Size(min = 1, max = 12) List<Clause> plan
    ) {}

    /** 调解员中途改人设用。role 指明改谁，其余只传要改的字段。 */
    public record PersonaPatch(@NotBlank String role, String position, String bottomLine,
                               List<String> lifeSituation, String notes) {}

    /** 越界让步的处理：accept = 接受风险 / retry = 重跑这一句。 */
    public record Resume(@NotBlank String decision) {}

    /**
     * planId 可选：来自某个已存版本就传，手写的就不传。
     * 传了也只是「声称」——服务端会拿条款内容再核一遍（可能带着未保存的改动）。
     */
    public record NegotiateCreate(
            @NotBlank String caseId,
            String planId,
            @NotNull @Size(min = 1, max = 12) List<Clause> plan,
            Integer maxRounds
    ) {}

    public record Analyze(
            @NotBlank String caseId,
            @NotBlank String party,
            @NotBlank String text
    ) {}

    /** 分叉的一支：改哪个人、改成什么。`label` 给界面上并排看。 */
    public record ForkVariant(
            @NotBlank String label,
            @NotBlank String role,
            String bottomLine,
            String position,
            String notes
    ) {}

    /**
     * 分叉实验（P5）：从第 atTurn **句**之后分成两支。
     *
     * <p>⚠️ 是「句」不是「轮」—— 一场里双方各说一句才算一轮，
     * 前端用 `roundsDone * party_count` 换算。
     */
    public record ForkCreate(
            @NotNull Integer atTurn,
            @NotNull @Size(min = 2, max = 2) List<ForkVariant> variants,
            Integer maxRounds
    ) {}

    /**
     * 敏感度扫描（P6）：把某一方的底线换 N 条，各跑一场短预演。
     *
     * <p>`values` 是**完整的底线文本**，不是单个数字 ——
     * 模型读的是整句话，改数字和改措辞都算「改底线」。
     */
    public record SensitivityCreate(
            @NotBlank String party,
            @NotNull @Size(min = 2, max = 6) List<@NotBlank String> values,
            Integer rounds
    ) {}

    /** 起草几份倾向不同的初始方案。结果不落库，调解员选中才存版本。 */
    public record PlanOptions(Integer count) {}

    /** 给一份方案做体检。**不调模型**，纯规则，几十毫秒。 */
    public record PlanCheck(@NotNull @Size(min = 1, max = 12) List<Clause> clauses) {}

    /** 开一个助手会话。caseId 可空 —— 主页那个助手没有案子。 */
    public record SessionStart(String caseId) {}

    /** 让助手从一段描述里整理出案子。 */
    public record CaseDraftAsk(@NotBlank @Size(max = 2000) String text) {}

    /**
     * 问助手一句话。上下文由 Java 从库里拼，前端**不用也不能**塞自己的判断进去。
     *
     * <p>`negId` 是调解员当前正在看的那场预演 —— 助手要靠它区分
     * 「本轮谈的方案」和「分析师刚出的推荐方案」。可空（主页/案子列表的助手）。
     */
    public record AssistantAsk(@NotBlank @Size(max = 500) String question,
                               @Size(max = 40) String negId) {}

    /**
     * 查法条 / 类案。
     *
     * <p>{@code includeOutcome} 决定类案里要不要带上判决结果。
     * <b>给调解员看可以，绝不能出现在喂给模拟当事人的内容里</b> ——
     * 当事人照着判项讨价还价，预演就不再是预演了（项目定义 §5.3）。
     */
    public record LawSearch(@NotBlank @Size(max = 500) String query,
                            Integer topK,
                            Boolean includeOutcome) {}

    /**
     * 看完预演，把方案往某个方向调。lean: toward_a / balanced / toward_b
     *
     * <p>`base`：以谁为起点 —— `plan`（本场谈的那一版）或
     * `recommendation`（分析师刚给的推荐方案）。
     */
    public record Revise(@NotBlank String lean, String note, String base) {}
}
