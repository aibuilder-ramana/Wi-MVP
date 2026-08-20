package com.wi.vibe.dto;

import jakarta.validation.constraints.NotBlank;

import java.util.List;

/**
 * Request payloads for the vibe server. Actor identity comes from the
 * {@code X-User-Id} header (resolved by the argument resolver), never from the
 * payload.
 */
public final class RequestDtos {

    private RequestDtos() {
    }

    public record CreateVibeRequest(
            @NotBlank String topic,
            String description) {
    }

    public record VibeDecisionRequest(@NotBlank String action, Long personId) {
    }

    public record InviteRequest(
            @NotBlank String inviteePhone) {
    }

    public record CreateGroupRequest(String title, List<String> memberPhones) {
    }
}