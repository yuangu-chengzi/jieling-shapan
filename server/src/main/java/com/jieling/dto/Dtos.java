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
            @NotNull @Size(min = 2, max = 4) List<Party> parties
    ) {}

    public record CasePatch(String title, String summary, List<Party> parties) {}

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

    public record NegotiateCreate(
            @NotBlank String caseId,
            @NotNull @Size(min = 1, max = 12) List<Clause> plan,
            Integer maxRounds
    ) {}

    public record Analyze(
            @NotBlank String caseId,
            @NotBlank String party,
            @NotBlank String text
    ) {}
}
