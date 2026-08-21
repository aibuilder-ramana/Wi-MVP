package com.wi.backend.chat.repository;
import com.wi.backend.chat.entity.ThreadMember;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Optional;

public interface ThreadMemberRepository extends JpaRepository<ThreadMember, Long> {
    @Modifying
    @Transactional
    void deleteByThreadId(Long threadId);

    List<ThreadMember> findByThreadId(Long threadId);

    Optional<ThreadMember> findByThreadIdAndUserId(Long threadId, Long userId);

    long countByThreadIdAndStatus(Long threadId, ThreadMember.Status status);

    List<ThreadMember> findByUserIdAndStatus(Long userId, ThreadMember.Status status);
}