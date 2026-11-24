package com.jieling.repo;

import com.jieling.domain.AssistantMessageEntity;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface AssistantRepo extends JpaRepository<AssistantMessageEntity, String> {
    List<AssistantMessageEntity> findByCaseIdOrderByCreatedAtAsc(String caseId);
    List<AssistantMessageEntity> findBySessionIdOrderByCreatedAtAsc(String sessionId);
    long countBySessionId(String sessionId);
    void deleteByCaseId(String caseId);
    void deleteBySessionId(String sessionId);
}
