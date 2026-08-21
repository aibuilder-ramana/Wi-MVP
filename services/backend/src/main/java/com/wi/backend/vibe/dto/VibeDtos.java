package com.wi.backend.vibe.dto;

import com.fasterxml.jackson.annotation.JsonAlias;
import jakarta.validation.constraints.NotBlank;
import java.util.List;

/**
 * Canonical DTOs for the Vibe domain — independent of chat.
 * This is the single source of truth for vibe requests/responses.
 * Chat module should import from here instead of duplicating.
 * Suggestion flow (type-ahead) and vibe-post flow (create/decide) both live here.
 */
public final class VibeDtos {

    private VibeDtos() {}

    // --- Suggestion flow (type-ahead, stub returns 0) ---

    /**
     * Request body for POST /api/vibe/suggest .
     * Accepts multiple field names for frontend flexibility.
     */
    public record VibeSuggestRequest(
            @JsonAlias({"text", "topic", "q"})
            String query
    ) {}

    public record SuggestedPerson(
            Long id,
            String displayName,
            String reason,
            double score
    ) {}

    public record VibeSuggestResponse(
            String query,
            List<SuggestedPerson> suggestions,
            int count
    ) {
        public static VibeSuggestResponse empty(String query) {
            return new VibeSuggestResponse(query, List.of(), 0);
        }
    }

    // --- Vibe-post flow (canonical, replaces chat's duplicates) ---

    public record CreateVibeRequest(
            @NotBlank String topic,
            String description
    ) {}

    public record VibeDecisionRequest(
            @NotBlank String action,
            Long personId
    ) {}

    public record VibeResponse(
            Long id,
            String topic,
            String description,
            Long createdBy,
            String status,
            Long threadId
    ) {}

    public record RecommendationResponse(
            Long id,
            Long vibePostId,
            Long suggestedUserId,
            double score,
            String state
    ) {}
}
