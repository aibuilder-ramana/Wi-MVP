package com.wi.backend.chat.entity;

import jakarta.persistence.*;

import com.wi.backend.user.entity.User;

import java.time.Instant;

// Every message query filters by thread_id and orders by id (insertion order) — a composite
// index on the pair is what actually makes both message listing and pagination cheap as a
// thread grows, instead of relying on a thread_id-only index plus a sort at query time.
@Entity
@Table(name = "chat_message", indexes = {
        @Index(name = "idx_chat_message_thread_id_id", columnList = "thread_id, id")
})
public class Message {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "thread_id")
    private ChatThread thread;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "sender_id")
    private User sender;

    @Column(nullable = false, length = 6000)
    private String body;

    // True when body is E2E ciphertext (base64) the server never decrypts — as opposed to a
    // plaintext message from before this existed, or from a GROUP/VIBE/SELF thread, which stay
    // plaintext in phase 1. Purely a display hint for clients; the server treats body as an
    // opaque string either way.
    @Column(nullable = false)
    private boolean encrypted = false;

    @Column(name = "sent_at", nullable = false)
    private Instant sentAt = Instant.now();

    protected Message() {
    }

    public Message(ChatThread thread, User sender, String body) {
        this(thread, sender, body, false);
    }

    public Message(ChatThread thread, User sender, String body, boolean encrypted) {
        this.thread = thread;
        this.sender = sender;
        this.body = body;
        this.encrypted = encrypted;
    }

    public Long getId() {
        return id;
    }

    public ChatThread getThread() {
        return thread;
    }

    public User getSender() {
        return sender;
    }

    public String getBody() {
        return body;
    }

    public boolean isEncrypted() {
        return encrypted;
    }

    public Instant getSentAt() {
        return sentAt;
    }
}