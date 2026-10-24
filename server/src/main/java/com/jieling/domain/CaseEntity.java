package com.jieling.domain;

import jakarta.persistence.*;
import java.time.Instant;

/** 一个案子。当事人以 JSON 存在一列里 —— 结构和 API 契约里的 parties 完全一致。 */
@Entity
@Table(name = "jl_case")
public class CaseEntity {

    @Id
    @Column(length = 40)
    private String caseId;

    @Column(nullable = false, length = 80)
    private String title;

    @Column(columnDefinition = "TEXT")
    private String summary;

    /** JSON 数组：[{role,name,position,bottom_line,life_situation,notes}] */
    @Column(columnDefinition = "TEXT")
    private String partiesJson;

    @Column(nullable = false)
    private Instant createdAt;

    @Column(nullable = false)
    private Instant updatedAt;

    protected CaseEntity() {}

    public CaseEntity(String caseId, String title, String summary, String partiesJson) {
        this.caseId = caseId;
        this.title = title;
        this.summary = summary;
        this.partiesJson = partiesJson;
        this.createdAt = Instant.now();
        this.updatedAt = this.createdAt;
    }

    public void touch() {
        this.updatedAt = Instant.now();
    }

    public String getCaseId() { return caseId; }
    public String getTitle() { return title; }
    public String getSummary() { return summary; }
    public String getPartiesJson() { return partiesJson; }
    public Instant getCreatedAt() { return createdAt; }
    public Instant getUpdatedAt() { return updatedAt; }

    public void setTitle(String title) { this.title = title; }
    public void setSummary(String summary) { this.summary = summary; }
    public void setPartiesJson(String partiesJson) { this.partiesJson = partiesJson; }
}
