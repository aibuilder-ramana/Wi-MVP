package com.wi.backend.vibe.service;

import com.wi.backend.vibe.dto.VibeDtos.SuggestedPerson;
import com.wi.backend.vibe.dto.VibeDtos.VibeSuggestResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.util.List;

/**
 * Standalone Vibe suggestion service — intentionally independent of
 * com.wi.backend.chat.VibeService / chat domain.
 *
 * Current behaviour: always returns 0 suggestions (stub).
 * Future: plug in real ranking / ML / graph logic here.
 */
@Service
public class VibeSuggestionService {

    private static final Logger log = LoggerFactory.getLogger(VibeSuggestionService.class);

    public VibeSuggestResponse suggest(String rawQuery) {
        String query = rawQuery == null ? "" : rawQuery.trim();
        log.info("vibe suggest query='{}' -> returning 0 suggestions (stub)", query);

        // STUB: return empty list. Keep method signature stable so mobile
        // and future logic can rely on it.
        List<SuggestedPerson> suggestions = List.of();
        return new VibeSuggestResponse(query, suggestions, 0);
    }
}
