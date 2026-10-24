package com.jieling.domain;

import jakarta.persistence.*;
import java.time.Instant;

/** 一个方案版本。version 在同一案子内自增。 */
@Entity
@Table(name = "jl_plan", indexes = @Index(name = "idx_plan_case", columnList = "caseId"))
public class PlanEntity {

    @Id
    @Column(length = 40)
    private String planId;

    @Column(nullable = false, length = 40)
    private String caseId;

    @Column(nullable = false)
    private int version;

    /** JSON 数组：[{clause_id, text}] */
    @Column(columnDefinition = "TEXT", nullable = false)
    private String clausesJson;

    @Column(length = 200)
    private String note;

    @Column(nullable = false)
    private Instant createdAt;

    protected PlanEntity() {}

    public PlanEntity(String planId, String caseId, int version,
                      String clausesJson, String note) {
        this.planId = planId;
        this.caseId = caseId;
        this.version = version;
        this.clausesJson = clausesJson;
        this.note = note == null ? "" : note;
        this.createdAt = Instant.now();
    }

    public String getPlanId() { return planId; }
    public String getCaseId() { return caseId; }
    public int getVersion() { return version; }
    public String getClausesJson() { return clausesJson; }
    public String getNote() { return note; }
    public Instant getCreatedAt() { return createdAt; }
}
