package com.jieling.repo;

import com.jieling.domain.NegotiationEntity;
import org.springframework.data.jpa.repository.JpaRepository;
import java.util.List;

public interface NegotiationRepo extends JpaRepository<NegotiationEntity, String> {
    List<NegotiationEntity> findByCaseIdOrderByCreatedAtDesc(String caseId);
    long countByCaseId(String caseId);
    List<NegotiationEntity> findByParentNegIdOrderByCreatedAtAsc(String parentNegId);
    /** 正在跑的敏感度扫描任务（P6）。任务在 Redis 里过期后要能找回来清掉。 */
    List<NegotiationEntity> findBySensitivityJobId(String jobId);
    void deleteByCaseId(String caseId);
}
