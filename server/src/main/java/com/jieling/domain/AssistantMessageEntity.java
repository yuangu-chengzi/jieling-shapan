package com.jieling.domain;

import jakarta.persistence.*;
import java.time.Instant;

/**
 * 助手对话的一条消息。
 *
 * <p>⚠️ 为什么存库里而不是放前端内存里：刷新一次就没了的东西，
 * 调解员不会信任。而且项目的硬约束是「Java 是唯一写者」——
 * 会话状态必须落在这里，不能让 Python 自己记。
 *
 * <p>（用户提过用 Redis 做持久化。这一步先用关系库就够了：
 * 单机、量小、没有多实例广播的需求。真要上 Redis，写者仍然是 Java。）
 */
@Entity
@Table(name = "jl_assistant_msg",
       indexes = @Index(name = "idx_amsg_case", columnList = "caseId,createdAt"))
public class AssistantMessageEntity {

    @Id
    @Column(length = 40)
    private String msgId;

    @Column(nullable = false, length = 40)
    private String caseId;

    /**
     * 属于哪个会话。老数据（加这个字段之前）是 null —— 那些不在任何会话里，
     * 也不该出现在「历史会话」里：它们正是用户抱怨的「一打开就有的内容」。
     */
    @Column(length = 40)
    private String sessionId;

    /** user = 调解员问的；assistant = 助手答的 */
    @Column(nullable = false, length = 16)
    private String role;

    @Column(columnDefinition = "TEXT", nullable = false)
    private String content;

    /**
     * 回答附带的法条原文（JSON 数组）。
     *
     * <p>**必须存**：重开对话时如果只显示回答、不显示条文，那些「依据」就成了
     * 无源之水 —— 而条文原文是代码查出来的唯一可信部分。
     */
    @Column(columnDefinition = "TEXT")
    private String sourcesJson;

    @Column(columnDefinition = "TEXT")
    private String warningsJson;

    @Column(nullable = false)
    private Instant createdAt;

    public String getMsgId() { return msgId; }
    public void setMsgId(String v) { this.msgId = v; }

    public String getCaseId() { return caseId; }
    public void setCaseId(String v) { this.caseId = v; }

    public String getSessionId() { return sessionId; }
    public void setSessionId(String v) { this.sessionId = v; }

    public String getRole() { return role; }
    public void setRole(String v) { this.role = v; }

    public String getContent() { return content; }
    public void setContent(String v) { this.content = v; }

    public String getSourcesJson() { return sourcesJson; }
    public void setSourcesJson(String v) { this.sourcesJson = v; }

    public String getWarningsJson() { return warningsJson; }
    public void setWarningsJson(String v) { this.warningsJson = v; }

    public Instant getCreatedAt() { return createdAt; }
    public void setCreatedAt(Instant v) { this.createdAt = v; }
}
