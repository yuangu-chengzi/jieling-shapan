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

    /**
     * 乐观锁：两个请求同时写同一场预演时，后提交的抛异常，而不是静默覆盖。
     *
     * <p>单实例下 {@code jobLocks} 已经串行化；这一列是换 PostgreSQL / 多实例
     * 之前的保险。`DEFAULT 0` 让已有数据加列时不用清库。
     */
    @Version
    @Column(columnDefinition = "BIGINT DEFAULT 0")
    private long version;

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

    /**
     * 分叉实验（P5）：这一场是从哪一场的哪个位置分出来的。
     *
     * <p>`parentNegId` 为空 = 正常的一场预演。分叉出来的两场，前 `forkAt` 句
     * 和父场完全一样（同一条对话历史），之后各自跑。
     */
    @Column(length = 40)
    private String parentNegId;

    /**
     * 复制了父场的前几句；0 = 不是分叉。
     *
     * <p>⚠️ 用 `Integer` 而不是 `int`：H2 的 `ddl-auto=update` 给已有表加
     * `not null` 列会失败（老数据没有值）。null 一律当 0 处理。
     */
    @Column
    private Integer forkAt;

    /** 这一支的标签，如「底线 2000」 */
    @Column(length = 80)
    private String branchLabel;

    /**
     * 最近一次敏感度扫描（P6）的结果。
     *
     * <p>⚠️ 扫描是**实验**，不改这一场的对话和推荐方案；结果放这里只为了
     * 刷新页面还能看。真正算它的是 Python worker，Java 仍然是唯一写者。
     */
    @Column(columnDefinition = "TEXT")
    private String sensitivityJson;

    /**
     * 正在跑的扫描任务 id。
     *
     * <p>⚠️ 扫描要跑一两分钟，浏览器刷新后不能把任务丢了 ——
     * 前端拿这个 id 接着轮询；结果落库后清空。
     */
    @Column(length = 40)
    private String sensitivityJobId;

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
    public String getParentNegId() { return parentNegId; }
    public Integer getForkAt() { return forkAt; }
    public String getBranchLabel() { return branchLabel; }
    public String getSensitivityJson() { return sensitivityJson; }
    public String getSensitivityJobId() { return sensitivityJobId; }
    public Instant getCreatedAt() { return createdAt; }
    public Instant getUpdatedAt() { return updatedAt; }

    public void setStatus(String status) { this.status = status; }
    public void setPersonasJson(String v) { this.personasJson = v; }
    public void setTurnsJson(String v) { this.turnsJson = v; }
    public void setRecommendationJson(String v) { this.recommendationJson = v; }
    public void setPendingJson(String v) { this.pendingJson = v; }
    public void setParentNegId(String v) { this.parentNegId = v; }
    public void setForkAt(Integer v) { this.forkAt = v; }
    public void setBranchLabel(String v) { this.branchLabel = v; }
    public void setSensitivityJson(String v) { this.sensitivityJson = v; }
    public void setSensitivityJobId(String v) { this.sensitivityJobId = v; }
}
