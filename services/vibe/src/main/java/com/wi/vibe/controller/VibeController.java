package com.wi.vibe.controller;

import com.wi.vibe.dto.RequestDtos.CreateVibeRequest;
import com.wi.vibe.dto.RequestDtos.InviteRequest;
import com.wi.vibe.dto.RequestDtos.VibeDecisionRequest;
import com.wi.vibe.dto.VibeDtos.RecommendationResponse;
import com.wi.vibe.dto.VibeDtos.VibeResponse;
import com.wi.vibe.service.VibeService;
import com.wi.vibe.web.CurrentUser;
import com.wi.vibe.web.UserContext;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;

import java.util.List;

/**
 * The vibe server's whole API surface: describe a vibe, read its
 * recommendations, refine (add/remove), finalize, and invite by phone.
 */
@RestController
@RequestMapping("/api/vibes")
public class VibeController {

    private final VibeService vibeService;

    public VibeController(VibeService vibeService) {
        this.vibeService = vibeService;
    }

    @PostMapping
    public VibeResponse create(@CurrentUser UserContext me,
                               @RequestBody @Valid CreateVibeRequest request) {
        return vibeService.create(me.id(), request);
    }

    @GetMapping("/{vibeId}/recommendations")
    public List<RecommendationResponse> recommendations(@PathVariable Long vibeId) {
        return vibeService.recommendations(vibeId);
    }

    @PostMapping("/{vibeId}/decide")
    public VibeResponse decide(@CurrentUser UserContext me, @PathVariable Long vibeId,
                               @RequestBody @Valid VibeDecisionRequest request) {
        return vibeService.decide(vibeId, me.id(), request);
    }

    @PostMapping("/{vibeId}/invite")
    public void inviteByPhone(@CurrentUser UserContext me, @PathVariable Long vibeId,
                              @RequestBody @Valid InviteRequest request) {
        vibeService.inviteByPhone(vibeId, me.id(), request);
    }
}