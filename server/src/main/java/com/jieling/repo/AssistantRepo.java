package com.jieling.repo;

import com.jieling.domain.AssistantMessageEntity;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface AssistantRepo extends JpaRepository<AssistantMessageEntity, String> {
    List<AssistantMessageEntity> findByCaseIdOrderByCreatedAtAsc(String caseId);
    void deleteByCaseId(String caseId);
}
