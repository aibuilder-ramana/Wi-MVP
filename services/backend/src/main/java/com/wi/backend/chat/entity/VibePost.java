package com.wi.backend.chat.entity;

import jakarta.persistence.*;

import com.wi.backend.user.entity.User;

import java.time.Instant;

@Entity
@Table(name = "vibe_post")
public class VibePost {

    public enum Status {
        DRAFT, BUILDING, DONE
    }

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(nullable = false, length = 4000)
    private String topic;

    @Column(length = 4000)
    private String description;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "created_by")
    private User createdBy;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private Status status = Status.DRAFT;

    @OneToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "thread_id")
    private ChatThread thread;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt = Instant.now();

    protected VibePost() {
    }

    public VibePost(String topic, String description, User createdBy) {
        this.topic = topic;
        this.description = description;
        this.createdBy = createdBy;
    }

    public Long getId() {
        return id;
    }

    public String getTopic() {
        return topic;
    }

    public String getDescription() {
        return description;
    }

    public User getCreatedBy() {
        return createdBy;
    }

    public Status getStatus() {
        return status;
    }

    public void setStatus(Status status) {
        this.status = status;
    }

    public ChatThread getThread() {
        return thread;
    }

    public void setThread(ChatThread thread) {
        this.thread = thread;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }
}