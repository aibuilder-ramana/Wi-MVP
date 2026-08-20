package com.wi.vibe.dto;

public final class VibeDtos {

    private VibeDtos() {
    }

    public record VibeResponse(
            Long id,
            String topic,
            String description,
            Long createdBy,
            String status,
            Long threadId) {
    }

    public record RecommendationResponse(
            Long id,
            Long vibePostId,
            Long suggestedUserId,
            String displayName,
            String phone,
            double score,
            String state) {
    }

    /** The chat backend's user (looked up over REST). */
    public record UserDto(Long id, String phone, String displayName) {
    }

    /** The thread id returned by the chat backend when a group is created. */
    public record ThreadDto(Long id) {
    }
}