package com.wi.backend.chat.repository;
import com.wi.backend.chat.entity.Message;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.Optional;

public interface MessageRepository extends JpaRepository<Message, Long> {

    List<Message> findByThreadIdOrderBySentAtAsc(Long threadId);

    Optional<Message> findFirstByThreadIdOrderBySentAtDesc(Long threadId);
}