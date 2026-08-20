package com.wi.vibe.entity;

import jakarta.persistence.*;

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

    /** The creator's user id in the chat backend. */
    @Column(name = "created_by", nullable = false)
    private Long createdBy;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private Status status = Status.DRAFT;

    /** The group thread id created in the chat backend once finalized. */
    @Column(name = "thread_id")
    private Long threadId;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt = Instant.now();

    protected VibePost() {
    }

    public VibePost(String topic, String description, Long createdBy) {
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

    public Long getCreatedBy() {
        return createdBy;
    }

    public Status getStatus() {
        return status;
    }

    public void setStatus(Status status) {
        this.status = status;
    }

    public Long getThreadId() {
        return threadId;
    }

    public void setThreadId(Long threadId) {
        this.threadId = threadId;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }
}