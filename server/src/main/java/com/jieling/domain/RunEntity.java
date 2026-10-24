package com.jieling.domain;

import jakarta.persistence.*;
import java.time.Instant;

/**
 * 一次预演记录。
 *
 * <p>⚠️ {@code clausesJson} 存的是**条款快照**，不是 planId 的引用。
 * 以后改了方案版本，历史记录也不会被污染 —— 这是「历史是真的历史」的前提。
 */
@Entity
@Table(name = "jl_run", indexes = @Index(name = "idx_run_case", columnList = "caseId,createdAt"))
public class RunEntity {

    @Id
    @Column(length = 40)
    private String runId;

    @Column(nullable = false, length = 40)
    private String caseId;

    @Column(length = 40)
    private String planId;

    /** 跑的时候实际用的条款快照。 */
    @Column(columnDefinition = "TEXT", nullable = false)
    private String clausesJson;

    /** 完整结果 JSON；没跑完时为空。 */
    @Column(columnDefinition = "TEXT")
    private String resultJson;

    /** running / done / failed */
    @Column(nullable = false, length = 16)
    private String status;

    @Column(columnDefinition = "TEXT")
    private String error;

    @Column(nullable = false)
    private Instant createdAt;

    protected RunEntity() {}

    public RunEntity(String runId, String caseId, String planId, String clausesJson) {
        this.runId = runId;
        this.caseId = caseId;
        this.planId = planId;
        this.clausesJson = clausesJson;
        this.status = "running";
        this.createdAt = Instant.now();
    }

    public void finish(String resultJson, String error) {
        this.resultJson = resultJson;
        this.error = error;
        this.status = resultJson != null ? "done" : "failed";
    }

    public String getRunId() { return runId; }
    public String getCaseId() { return caseId; }
    public String getPlanId() { return planId; }
    public String getClausesJson() { return clausesJson; }
    public String getResultJson() { return resultJson; }
    public String getStatus() { return status; }
    public String getError() { return error; }
    public Instant getCreatedAt() { return createdAt; }
}
