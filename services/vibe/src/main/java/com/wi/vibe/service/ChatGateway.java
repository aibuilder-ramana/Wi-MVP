package com.wi.vibe.service;

import com.wi.vibe.dto.VibeDtos.ThreadDto;
import com.wi.vibe.dto.VibeDtos.UserDto;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import java.util.LinkedHashMap;
import java.util.List;

/**
 * The only coupling between the vibe server and the chat backend: user lookups
 * and materializing the final group thread. Everything vibe-specific lives
 * here and in the vibe database; nothing about vibes is left in the chat
 * backend. The underlying client is the {@code chatRestClient} bean (see
 * ChatConfig) so tests can rebind it to a mock.
 */
@Component
public class ChatGateway {

    private final RestClient.Builder builder;
    private volatile RestClient client;

    public ChatGateway(RestClient.Builder chatRestClientBuilder) {
        this.builder = chatRestClientBuilder;
    }

    /**
     * Built lazily on first use so tests can bind a mock to the shared builder
     * before any chat call happens; the mock then lands in the real client.
     */
    private RestClient client() {
        RestClient current = client;
        if (current == null) {
            synchronized (this) {
                current = client;
                if (current == null) {
                    current = builder.build();
                    client = current;
                }
            }
        }
        return current;
    }

    /**
     * Test hook: drop the cached client so a freshly bound mock (bound to the
     * shared builder) is picked up by the next call.
     */
    public void resetClient() {
        synchronized (this) {
            client = null;
        }
    }

    /** Existing Wi user by id (chat backend owns the user table). */
    public UserDto user(Long userId) {
        return client().get()
                .uri("/api/users/{id}", userId)
                .retrieve()
                .onStatus(HttpStatusCode::isError, (request, response) -> {
                    throw new IllegalArgumentException(
                            "No Wi user with id " + userId + " (" + response.getStatusCode() + ")");
                })
                .body(UserDto.class);
    }

    /** Every registered Wi user — the circle used for vibe suggestions. */
    public List<UserDto> users() {
        return client().get()
                .uri("/api/users")
                .retrieve()
                .body(new org.springframework.core.ParameterizedTypeReference<>() {
                });
    }

    /** Create the final group thread; Wi users get approval requests, unknown phones invites. */
    public ThreadDto createGroup(Long actorId, String title, List<String> memberPhones) {
        var body = new LinkedHashMap<String, Object>();
        body.put("title", title);
        body.put("memberPhones", memberPhones);
        body.put("approveFirst", true);
        return client().post()
                .uri("/api/threads/groups")
                .header("X-User-Id", String.valueOf(actorId))
                .contentType(MediaType.APPLICATION_JSON)
                .body(body)
                .retrieve()
                .onStatus(HttpStatusCode::isError, (request, response) -> {
                    String message = new String(response.getBody().readAllBytes(),
                            java.nio.charset.StandardCharsets.UTF_8);
                    throw new IllegalArgumentException(
                            "Chat backend rejected group creation: " +
                                    (message.isBlank() ? response.getStatusCode() : message));
                })
                .body(ThreadDto.class);
    }
}