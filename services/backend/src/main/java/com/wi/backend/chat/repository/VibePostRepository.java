package com.wi.backend.chat.repository;
import com.wi.backend.chat.entity.VibePost;
import org.springframework.data.jpa.repository.JpaRepository;

public interface VibePostRepository extends JpaRepository<VibePost, Long> {
}