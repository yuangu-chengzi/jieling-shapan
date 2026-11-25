package com.jieling.repo;

import com.jieling.domain.NegotiationEntity;
import org.springframework.data.jpa.repository.JpaRepository;
import java.util.List;

public interface NegotiationRepo extends JpaRepository<NegotiationEntity, String> {
    List<NegotiationEntity> findByCaseIdOrderByCreatedAtDesc(String caseId);
    List<NegotiationEntity> findByParentNegIdOrderByCreatedAtAsc(String parentNegId);
    void deleteByCaseId(String caseId);
}
