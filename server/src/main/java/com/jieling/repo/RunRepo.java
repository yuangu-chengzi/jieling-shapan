package com.jieling.repo;

import com.jieling.domain.RunEntity;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import java.util.List;

public interface RunRepo extends JpaRepository<RunEntity, String> {
    List<RunEntity> findByCaseIdOrderByCreatedAtDesc(String caseId, Pageable page);
    long countByCaseId(String caseId);
    void deleteByCaseId(String caseId);
}
