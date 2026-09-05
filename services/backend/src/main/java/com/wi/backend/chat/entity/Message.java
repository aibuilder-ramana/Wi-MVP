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

    @Column(nullable = false, length = 4000)
    private String body;

    @Column(name = "sent_at", nullable = false)
    private Instant sentAt = Instant.now();

    protected Message() {
    }

    public Message(ChatThread thread, User sender, String body) {
        this.thread = thread;
        this.sender = sender;
        this.body = body;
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

    public Instant getSentAt() {
        return sentAt;
    }
}