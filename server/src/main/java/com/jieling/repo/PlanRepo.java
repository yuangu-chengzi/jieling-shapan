package com.jieling.repo;

import com.jieling.domain.PlanEntity;
import org.springframework.data.jpa.repository.JpaRepository;
import java.util.List;

public interface PlanRepo extends JpaRepository<PlanEntity, String> {
    List<PlanEntity> findByCaseIdOrderByVersionAsc(String caseId);
    int countByCaseId(String caseId);
    void deleteByCaseId(String caseId);
}
