package com.jieling.domain;

import jakarta.persistence.*;
import java.time.Instant;

/**
 * 一场多轮对抗预演。
 *
 * <p>状态全部存这里（Java 是唯一写者）：方案、双方人设、对话轮次、推荐方案。
 * 人设在过程中可以被调解员改动，改动直接覆盖 personasJson —— 下一轮生效。
 */
@Entity
@Table(name = "jl_negotiation",
       indexes = @Index(name = "idx_neg_case", columnList = "caseId,createdAt"))
public class NegotiationEntity {

    @Id
    @Column(length = 40)
    private String negId;

    @Column(nullable = false, length = 40)
    private String caseId;

    @Column(nullable = false, length = 16)
    private String status;          // running / done

    @Column(nullable = false)
    private int maxRounds;

    @Column(columnDefinition = "TEXT", nullable = false)
    private String planJson;

    /**
     * 这份方案来自哪个版本；调解员手写的没有版本，就是 null。
     *
     * <p>⚠️ 只有 planJson 是不够的 —— 案子里可能已经存了 v1..v4，
     * 界面上必须能说清「本场预演谈的是哪一版」。
     */
    @Column(length = 40)
    private String planId;

    /** 显示用："v3" / "v3（含未保存修改）" / "草稿（未存版本）"。由 Java 算，前端只显示。 */
    @Column(length = 80)
    private String planLabel;

    /** {"甲方": {...}, "乙方": {...}} —— 调解员改人设时直接覆盖 */
    @Column(columnDefinition = "TEXT", nullable = false)
    private String personasJson;

    /** 对话轮次数组 */
    @Column(columnDefinition = "TEXT")
    private String turnsJson;

    @Column(columnDefinition = "TEXT")
    private String recommendationJson;

    /**
     * 一句被「越界让步」拦下来的发言，等调解员决定（P2）。
     *
     * <p>⚠️ 它**不属于 turnsJson** —— 调解员还没接受，就不是这场对话的一部分。
     * 存这里是为了刷新页面后卡片还在，而不是从 Python 的内存里找。
     */
    @Column(columnDefinition = "TEXT")
    private String pendingJson;

    @Column(nullable = false)
    private Instant createdAt;

    @Column(nullable = false)
    private Instant updatedAt;

    protected NegotiationEntity() {}

    public NegotiationEntity(String negId, String caseId, int maxRounds,
                             String planJson, String planId, String planLabel,
                             String personasJson) {
        this.negId = negId;
        this.caseId = caseId;
        this.status = "running";
        this.maxRounds = maxRounds;
        this.planJson = planJson;
        this.planId = planId;
        this.planLabel = planLabel;
        this.personasJson = personasJson;
        this.turnsJson = "[]";
        this.createdAt = Instant.now();
        this.updatedAt = this.createdAt;
    }

    public void touch() { this.updatedAt = Instant.now(); }

    public String getNegId() { return negId; }
    public String getCaseId() { return caseId; }
    public String getStatus() { return status; }
    public int getMaxRounds() { return maxRounds; }
    public String getPlanJson() { return planJson; }
    public String getPlanId() { return planId; }
    public String getPlanLabel() { return planLabel; }
    public String getPersonasJson() { return personasJson; }
    public String getTurnsJson() { return turnsJson; }
    public String getRecommendationJson() { return recommendationJson; }
    public String getPendingJson() { return pendingJson; }
    public Instant getCreatedAt() { return createdAt; }
    public Instant getUpdatedAt() { return updatedAt; }

    public void setStatus(String status) { this.status = status; }
    public void setPersonasJson(String v) { this.personasJson = v; }
    public void setTurnsJson(String v) { this.turnsJson = v; }
    public void setRecommendationJson(String v) { this.recommendationJson = v; }
    public void setPendingJson(String v) { this.pendingJson = v; }
}
