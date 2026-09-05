package com.wi.backend.vibe.controller;

import com.wi.backend.vibe.dto.VibeDtos.VibeSuggestRequest;
import com.wi.backend.vibe.dto.VibeDtos.VibeSuggestResponse;
import com.wi.backend.vibe.service.VibeSuggestionService;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;

/**
 * Independent Vibe API — separate from /api/vibes (chat-coupled) and /api/threads.
 * This is the endpoint the Vibe composer in the app hits while typing.
 */
@RestController
@RequestMapping("/api/vibe")
public class VibeController {

    private final VibeSuggestionService vibeSuggestionService;

    public VibeController(VibeSuggestionService vibeSuggestionService) {
        this.vibeSuggestionService = vibeSuggestionService;
    }

    /**
     * POST /api/vibe/suggest  { "query": "weekend brunch" } -> { suggestions: [], count: 0 }
     * Also accepts { "text": "..."} or { "topic": "..."} via @JsonAlias.
     */
    @PostMapping("/suggest")
    public VibeSuggestResponse suggest(@RequestBody(required = false) VibeSuggestRequest request) {
        String query = request != null ? request.query() : "";
        return vibeSuggestionService.suggest(query);
    }

    /**
     * GET /api/vibe/suggestions?q=weekend%20brunch
     * Convenience for simple testing / query-param style callers.
     */
    @GetMapping("/suggestions")
    public VibeSuggestResponse suggestions(@RequestParam(value = "q", required = false) String q,
                                           @RequestParam(value = "query", required = false) String query) {
        String effective = q != null ? q : (query != null ? query : "");
        return vibeSuggestionService.suggest(effective);
    }

    /**
     * GET /api/vibe/health — quick probe that the standalone vibe service is wired.
     */
    @GetMapping("/health")
    public String health() {
        return "vibe:ok";
    }
}
