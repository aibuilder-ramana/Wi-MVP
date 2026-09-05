package com.wi.backend.user.entity;

import jakarta.persistence.*;

import java.time.Instant;

@Entity
@Table(name = "wi_user", uniqueConstraints = @UniqueConstraint(columnNames = "phone"))
public class User {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(nullable = false, unique = true)
    private String phone;

    @Column(nullable = false)
    private String displayName;

    @Column(nullable = false)
    private Instant createdAt = Instant.now();

    private Instant lastActiveAt;

    // Base64 Tink public keyset — clients encrypt messages to this user with it. Nullable: not
    // every client has generated/uploaded a keypair yet (older app version, or a device that
    // never opened the app after this shipped). Server never sees the matching private key.
    private String publicKey;

    protected User() {
    }

    public User(String phone, String displayName) {
        this.phone = phone;
        this.displayName = displayName;
    }

    public Long getId() {
        return id;
    }

    public String getPhone() {
        return phone;
    }

    public String getDisplayName() {
        return displayName;
    }

    public void setDisplayName(String displayName) {
        this.displayName = displayName;
    }

    public Instant getCreatedAt() {
        return createdAt;
    }

    public Instant getLastActiveAt() {
        return lastActiveAt;
    }

    public void setLastActiveAt(Instant lastActiveAt) {
        this.lastActiveAt = lastActiveAt;
    }

    public String getPublicKey() {
        return publicKey;
    }

    public void setPublicKey(String publicKey) {
        this.publicKey = publicKey;
    }
}