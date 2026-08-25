package com.wi.backend.media.entity;

import jakarta.persistence.*;

import java.time.Instant;

/**
 * A media item attached to either a user (e.g. profile photos) or a message
 * (attachments). One owner can hold many media rows.
 *
 * Ownership is tracked via plain owner-id columns (userId / messageId) instead
 * of JPA relations on purpose: media is a top-level shared module, so both the
 * user and chat modules can depend on it without creating an entity-graph
 * cycle (a message belongs to chat, a user to the user module).
 */
@Entity
@Table(name = "media")
public class Media {

    public enum Kind {
        PROFILE_PHOTO, IMAGE, VIDEO, AUDIO, FILE
    }

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "user_id")
    private Long userId;

    @Column(name = "message_id")
    private Long messageId;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private Kind kind;

    @Column(nullable = false)
    private String url;

    @Column(name = "content_type")
    private String contentType;

    @Column(name = "size_bytes")
    private Long sizeBytes;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt = Instant.now();

    protected Media() {
    }

    public Media(Long userId, Long messageId, Kind kind, String url, String contentType, Long sizeBytes) {
        this.userId = userId;
        this.messageId = messageId;
        this.kind = kind;
        this.url = url;
        this.contentType = contentType;
        this.sizeBytes = sizeBytes;
    }

    public Long getId() {
        return id;
    }

    public Long getUserId() {
        return userId;
    }

    public Long getMessageId() {
        return messageId;
    }

    public Kind getKind() {
        return kind;
    }

    public String getUrl() {
        return url;
    }

    public String getContentType() {
        return contentType;
    }

    public Long getSizeBytes() {
        return sizeBytes;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }
}