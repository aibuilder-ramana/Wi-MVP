package com.wi.backend.vibe.dto;

import com.fasterxml.jackson.annotation.JsonAlias;
import java.util.List;

/**
 * DTOs for the standalone Vibe suggestion service.
 * Independent of com.wi.backend.chat — this package owns the
 * "type something -> get people suggestions" flow stub.
 */
public final class VibeDtos {

    private VibeDtos() {}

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
}
