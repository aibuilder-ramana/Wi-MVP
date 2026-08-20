package com.wi.vibe.dao;

import com.wi.vibe.entity.Recommendation;
import com.wi.vibe.entity.VibePost;
import com.wi.vibe.repository.RecommendationRepository;
import com.wi.vibe.repository.VibePostRepository;
import org.springframework.stereotype.Component;

import java.util.List;

@Component
public class VibeDao {

    private final VibePostRepository vibeRepository;
    private final RecommendationRepository recommendationRepository;

    public VibeDao(VibePostRepository vibeRepository,
                   RecommendationRepository recommendationRepository) {
        this.vibeRepository = vibeRepository;
        this.recommendationRepository = recommendationRepository;
    }

    public VibePost createVibe(String topic, String description, Long createdBy) {
        return vibeRepository.save(new VibePost(topic, description, createdBy));
    }

    public VibePost getVibe(Long id) {
        return vibeRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Vibe post not found: " + id));
    }

    public VibePost markBuilding(VibePost vibe) {
        vibe.setStatus(VibePost.Status.BUILDING);
        return vibeRepository.save(vibe);
    }

    public VibePost markDone(VibePost vibe, Long threadId) {
        vibe.setStatus(VibePost.Status.DONE);
        vibe.setThreadId(threadId);
        return vibeRepository.save(vibe);
    }

    public Recommendation recommend(VibePost vibe, Long personId, String displayName,
                                    String phone, double score) {
        return recommendationRepository.save(
                new Recommendation(vibe, personId, displayName, phone, score));
    }

    public List<Recommendation> listRecommendations(Long vibePostId) {
        return recommendationRepository.findByVibePostIdOrderByScoreDesc(vibePostId);
    }

    public void setRecommendationState(Recommendation recommendation, Recommendation.State state) {
        recommendation.setState(state);
        recommendationRepository.save(recommendation);
    }
}