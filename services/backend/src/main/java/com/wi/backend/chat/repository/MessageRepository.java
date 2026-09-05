package com.wi.backend.chat.repository;
import com.wi.backend.chat.entity.Message;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Optional;

public interface MessageRepository extends JpaRepository<Message, Long> {

    List<Message> findByThreadIdOrderBySentAtAsc(Long threadId);

    Optional<Message> findFirstByThreadIdOrderBySentAtDesc(Long threadId);

    long countByThreadId(Long threadId);

    // Cursor pagination by id (== insertion/sentAt order, but a stable, unique, indexed
    // surrogate — no tie-breaking headaches a timestamp cursor would have). Newest-first;
    // callers reverse to ascending for display.
    List<Message> findByThreadIdOrderByIdDesc(Long threadId, Pageable pageable);

    List<Message> findByThreadIdAndIdLessThanOrderByIdDesc(Long threadId, Long beforeId, Pageable pageable);

    // Forward cursor — "what's newer than the last message I already have", ascending since
    // there's no need to reverse a page that's already in the right order for appending.
    List<Message> findByThreadIdAndIdGreaterThanOrderByIdAsc(Long threadId, Long afterId, Pageable pageable);

    @Modifying
    @Transactional
    void deleteByThreadId(Long threadId);
}