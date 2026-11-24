package com.jieling.repo;

import com.jieling.domain.AssistantSessionEntity;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface AssistantSessionRepo extends JpaRepository<AssistantSessionEntity, String> {
    /** 历史会话：最近说话的排前面 */
    List<AssistantSessionEntity> findAllByOrderByLastAtDesc(Pageable page);
}
