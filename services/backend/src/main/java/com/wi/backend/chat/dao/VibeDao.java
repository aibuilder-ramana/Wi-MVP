package com.wi.backend.chat.dao;

import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.Recommendation;
import com.wi.backend.user.entity.User;
import com.wi.backend.chat.entity.VibePost;
import com.wi.backend.chat.repository.RecommendationRepository;
import com.wi.backend.chat.repository.VibePostRepository;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@Repository
public class VibeDao {

    private final VibePostRepository vibeRepository;
    private final RecommendationRepository recommendationRepository;

    public VibeDao(VibePostRepository vibeRepository,
                   RecommendationRepository recommendationRepository) {
        this.vibeRepository = vibeRepository;
        this.recommendationRepository = recommendationRepository;
    }

    @Transactional
    public VibePost createVibe(String topic, String description, User createdBy) {
        return vibeRepository.save(new VibePost(topic, description, createdBy));
    }

    public VibePost getVibe(Long id) {
        return vibeRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Vibe post not found: " + id));
    }

    @Transactional
    public VibePost markBuilding(VibePost vibe) {
        vibe.setStatus(VibePost.Status.BUILDING);
        return vibeRepository.save(vibe);
    }

    @Transactional
    public VibePost markDone(VibePost vibe, ChatThread thread) {
        vibe.setStatus(VibePost.Status.DONE);
        vibe.setThread(thread);
        return vibeRepository.save(vibe);
    }

    @Transactional
    public Recommendation recommend(VibePost vibe, User suggestedUser, double score) {
        return recommendationRepository.save(new Recommendation(vibe, suggestedUser, score));
    }

    public List<Recommendation> listRecommendations(Long vibePostId) {
        return recommendationRepository.findByVibePostIdOrderByScoreDesc(vibePostId);
    }

    @Transactional
    public void setRecommendationState(Recommendation recommendation, Recommendation.State state) {
        recommendation.setState(state);
        recommendationRepository.save(recommendation);
    }

    /** Unlink (not delete) the vibe from its group — the vibe's own history/recommendations survive. */
    @Transactional
    public void unlinkThread(Long threadId) {
        vibeRepository.unlinkThread(threadId);
    }
}