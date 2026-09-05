package com.wi.backend.chat.repository;
import com.wi.backend.chat.entity.ChatThread;
import org.springframework.data.jpa.repository.JpaRepository;

public interface ChatThreadRepository extends JpaRepository<ChatThread, Long> {
}