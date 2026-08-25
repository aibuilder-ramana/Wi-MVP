package com.wi.backend.chat.entity;

import jakarta.persistence.*;

import com.wi.backend.user.entity.User;

import java.time.Instant;

@Entity
@Table(name = "thread_member",
        uniqueConstraints = @UniqueConstraint(columnNames = {"thread_id", "user_id"}))
public class ThreadMember {

    public enum Status {
        PENDING_APPROVAL,
        ACCEPTED,
        REMOVED,
        LEFT
    }

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "thread_id")
    private ChatThread thread;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "user_id")
    private User user;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private Status status;

    @Column(name = "can_add_members", nullable = false)
    private boolean canAddMembers = false;

    @Column(name = "joined_at", nullable = false)
    private Instant joinedAt = Instant.now();

    @Column(name = "left_at")
    private Instant leftAt;

    protected ThreadMember() {
    }

    public ThreadMember(ChatThread thread, User user, Status status, boolean canAddMembers) {
        this.thread = thread;
        this.user = user;
        this.status = status;
        this.canAddMembers = canAddMembers;
    }

    public Long getId() {
        return id;
    }

    public ChatThread getThread() {
        return thread;
    }

    public User getUser() {
        return user;
    }

    public Status getStatus() {
        return status;
    }

    public void setStatus(Status status) {
        this.status = status;
    }

    public boolean isCanAddMembers() {
        return canAddMembers;
    }

    public void setCanAddMembers(boolean canAddMembers) {
        this.canAddMembers = canAddMembers;
    }

    public Instant getJoinedAt() {
        return joinedAt;
    }

    public void setJoinedAt(Instant joinedAt) {
        this.joinedAt = joinedAt;
    }

    public Instant getLeftAt() {
        return leftAt;
    }

    public void setLeftAt(Instant leftAt) {
        this.leftAt = leftAt;
    }
}