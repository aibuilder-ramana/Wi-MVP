package com.wi.vibe.repository;

import com.wi.vibe.entity.Recommendation;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface RecommendationRepository extends JpaRepository<Recommendation, Long> {

    List<Recommendation> findByVibePostIdOrderByScoreDesc(Long vibePostId);
}