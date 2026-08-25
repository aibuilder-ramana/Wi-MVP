package com.wi.backend.chat.entity;

import jakarta.persistence.*;

import com.wi.backend.user.entity.User;

import java.time.Instant;

@Entity
@Table(name = "recommendation")
public class Recommendation {

    public enum State {
        SUGGESTED, ADDED, REMOVED
    }

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "vibe_post_id")
    private VibePost vibePost;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "suggested_user_id")
    private User suggestedUser;

    @Column(nullable = false)
    private double score;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private State state = State.SUGGESTED;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt = Instant.now();

    protected Recommendation() {
    }

    public Recommendation(VibePost vibePost, User suggestedUser, double score) {
        this.vibePost = vibePost;
        this.suggestedUser = suggestedUser;
        this.score = score;
    }

    public Long getId() {
        return id;
    }

    public VibePost getVibePost() {
        return vibePost;
    }

    public User getSuggestedUser() {
        return suggestedUser;
    }

    public double getScore() {
        return score;
    }

    public void setScore(double score) {
        this.score = score;
    }

    public State getState() {
        return state;
    }

    public void setState(State state) {
        this.state = state;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }
}