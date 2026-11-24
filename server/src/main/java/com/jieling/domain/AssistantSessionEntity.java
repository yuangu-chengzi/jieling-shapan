package com.jieling.domain;

import jakarta.persistence.*;
import java.time.Instant;

/**
 * 助手的一次对话（会话）。
 *
 * <p>为什么要会话（2026-11-22 用户反馈）：
 * 原来助手的历史是「这个案子的全部消息」，**一进案子就全铺出来** ——
 * 用户的感受是「我刚打开就已经有内容了」，像上次没说完的话被硬接上。
 *
 * <p>规则：进案子 / 点主页助手 = **新开一个会话**；旧的在「历史会话」里按时间找。
 *
 * <p>{@code caseId} 可以为空 —— 主页那个助手没有案子，用户可能只是问个通用问题。
 */
@Entity
@Table(name = "jl_assistant_session",
       indexes = @Index(name = "idx_asess_last", columnList = "lastAt"))
public class AssistantSessionEntity {

    @Id
    @Column(length = 40)
    private String sessionId;

    /** 没有案子的会话（主页助手）这里是 null */
    @Column(length = 40)
    private String caseId;

    /**
     * 案子标题的**快照**。
     *
     * <p>存快照而不是每次 join 查案子：案子被删了以后，
     * 历史会话列表里还得看得出「这是当时哪个案子」。
     */
    @Column(length = 120)
    private String caseTitle;

    @Column(nullable = false)
    private Instant startedAt;

    @Column(nullable = false)
    private Instant lastAt;

    protected AssistantSessionEntity() {}

    public AssistantSessionEntity(String sessionId, String caseId, String caseTitle) {
        this.sessionId = sessionId;
        this.caseId = caseId;
        this.caseTitle = caseTitle;
        this.startedAt = Instant.now();
        this.lastAt = this.startedAt;
    }

    /** 有新消息就摸一下，历史会话按它倒序 */
    public void touch() { this.lastAt = Instant.now(); }

    public String getSessionId() { return sessionId; }
    public String getCaseId() { return caseId; }
    public String getCaseTitle() { return caseTitle; }
    public Instant getStartedAt() { return startedAt; }
    public Instant getLastAt() { return lastAt; }
}
