package com.wi.backend.chat.controller;

import com.wi.backend.chat.dto.ChatDtos.ThreadResponse;
import com.wi.backend.chat.dto.RequestDtos.CreateDirectThreadRequest;
import com.wi.backend.chat.dto.RequestDtos.CreateGroupRequest;
import com.wi.backend.chat.dto.RequestDtos.InviteRequest;
import com.wi.backend.vibe.dto.VibeDtos.CreateVibeRequest;
import com.wi.backend.vibe.dto.VibeDtos.RecommendationResponse;
import com.wi.backend.vibe.dto.VibeDtos.VibeDecisionRequest;
import com.wi.backend.vibe.dto.VibeDtos.VibeResponse;
import com.wi.backend.chat.service.MembershipService;
import com.wi.backend.chat.service.ThreadService;
import com.wi.backend.chat.service.VibeService;
import com.wi.backend.user.web.CurrentUser;
import com.wi.backend.user.web.UserContext;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;

import com.wi.backend.chat.dto.ChatDtos.ApprovalResponse;
import com.wi.backend.chat.dto.ChatDtos.MemberResponse;
import com.wi.backend.chat.dto.RequestDtos.UpdateTitleRequest;
import java.util.List;

@RestController
@RequestMapping("/api")
public class ThreadController {

    private final ThreadService threadService;
    private final VibeService vibeService;
    private final MembershipService membershipService;

    public ThreadController(ThreadService threadService, VibeService vibeService, MembershipService membershipService) {
        this.threadService = threadService;
        this.vibeService = vibeService;
        this.membershipService = membershipService;
    }

    @GetMapping("/threads")
    public java.util.List<ThreadResponse> myThreads(@CurrentUser UserContext me) {
        return threadService.myThreads(me.id());
    }

    /** A single thread by id, for a client that already knows which one it wants — avoids
     *  fetching the requester's entire thread list just to read one entry. */
    @GetMapping("/threads/{threadId}")
    public ThreadResponse getThread(@CurrentUser UserContext me, @PathVariable Long threadId) {
        return threadService.getThread(threadId, me.id());
    }

    /** Groups you've been added to via a vibe (or invite) that you haven't accepted/declined yet. */
    @GetMapping("/approvals/pending")
    public List<ApprovalResponse> pendingApprovals(@CurrentUser UserContext me) {
        return membershipService.pendingApprovalsFor(me.id());
    }

    @GetMapping("/threads/{threadId}/members")
    public java.util.List<MemberResponse> members(@CurrentUser UserContext me, @PathVariable Long threadId) {
        return threadService.members(threadId, me.id());
    }

    @PostMapping("/threads/direct")
    public ThreadResponse startDirect(@CurrentUser UserContext me,
                                      @RequestBody @Valid CreateDirectThreadRequest request) {
        return threadService.startDirectConversation(me.id(), request);
    }

    @DeleteMapping("/threads/{threadId}")
    public void deleteThread(@CurrentUser UserContext me, @PathVariable Long threadId) {
        threadService.deleteThread(threadId, me.id());
    }

    @PutMapping("/threads/{threadId}")
    public ThreadResponse updateTitle(@CurrentUser UserContext me, @PathVariable Long threadId,
                                      @RequestBody @Valid UpdateTitleRequest request) {
        return threadService.updateTitle(threadId, me.id(), request.title());
    }

    @PostMapping("/threads/groups")
    public ThreadResponse createGroup(@CurrentUser UserContext me,
                                      @RequestBody @Valid CreateGroupRequest request) {
        return threadService.createGroup(me.id(), request);
    }

    @PostMapping("/vibes")
    public VibeResponse createVibe(@CurrentUser UserContext me,
                                   @RequestBody @Valid CreateVibeRequest request) {
        return vibeService.create(me.id(), request);
    }

    @GetMapping("/vibes/{vibeId}/recommendations")
    public List<RecommendationResponse> recommendations(@PathVariable Long vibeId) {
        return vibeService.recommendations(vibeId);
    }

    @PostMapping("/vibes/{vibeId}/decide")
    public VibeResponse decideVibe(@CurrentUser UserContext me, @PathVariable Long vibeId,
                                   @RequestBody @Valid VibeDecisionRequest request) {
        return vibeService.decide(vibeId, me.id(), request);
    }

    @PostMapping("/vibes/{vibeId}/invite")
    public void inviteByPhone(@CurrentUser UserContext me, @PathVariable Long vibeId,
                              @RequestBody @Valid InviteRequest request) {
        vibeService.inviteByPhone(vibeId, me.id(), request);
    }
}