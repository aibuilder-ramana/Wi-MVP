package com.wi.vibe.repository;

import com.wi.vibe.entity.VibePost;
import org.springframework.data.jpa.repository.JpaRepository;

public interface VibePostRepository extends JpaRepository<VibePost, Long> {
}