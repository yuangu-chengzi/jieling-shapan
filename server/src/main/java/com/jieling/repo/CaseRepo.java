package com.jieling.repo;

import com.jieling.domain.CaseEntity;
import org.springframework.data.jpa.repository.JpaRepository;
import java.util.List;

public interface CaseRepo extends JpaRepository<CaseEntity, String> {
    List<CaseEntity> findAllByOrderByUpdatedAtDesc();
}
