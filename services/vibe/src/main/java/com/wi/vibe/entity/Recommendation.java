package com.wi.vibe.entity;

import jakarta.persistence.*;

import java.time.Instant;

/**
 * A person held against a vibe. User identity lives in the chat backend, so we
 * snapshot displayName/phone at add time; {@code personId} is the chat user id
 * (or null when the person was invited by phone and has not signed up yet).
 */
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

    @Column(name = "person_id")
    private Long personId;

    @Column(name = "display_name", length = 200)
    private String displayName;

    @Column(name = "phone", length = 40)
    private String phone;

    @Column(nullable = false)
    private double score;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private State state = State.SUGGESTED;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt = Instant.now();

    protected Recommendation() {
    }

    public Recommendation(VibePost vibePost, Long personId, String displayName, String phone, double score) {
        this.vibePost = vibePost;
        this.personId = personId;
        this.displayName = displayName;
        this.phone = phone;
        this.score = score;
    }

    public Long getId() {
        return id;
    }

    public VibePost getVibePost() {
        return vibePost;
    }

    public Long getPersonId() {
        return personId;
    }

    public String getDisplayName() {
        return displayName;
    }

    public String getPhone() {
        return phone;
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