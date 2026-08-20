package com.wi.backend.chat.controller;

import com.wi.backend.chat.dto.ChatDtos.ApprovalResponse;
import com.wi.backend.chat.dto.ChatDtos.MemberResponse;
import com.wi.backend.chat.dto.ChatDtos.ThreadResponse;
import com.wi.backend.chat.dto.RequestDtos.CreateDirectThreadRequest;
import com.wi.backend.chat.dto.RequestDtos.CreateGroupRequest;
import com.wi.backend.chat.service.MembershipService;
import com.wi.backend.chat.service.ThreadService;
import com.wi.backend.user.web.CurrentUser;
import com.wi.backend.user.web.UserContext;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;

import java.util.List;

@RestController
@RequestMapping("/api")
public class ThreadController {

    private final ThreadService threadService;
    private final MembershipService membershipService;

    public ThreadController(ThreadService threadService, MembershipService membershipService) {
        this.threadService = threadService;
        this.membershipService = membershipService;
    }

    @GetMapping("/threads")
    public List<ThreadResponse> myThreads(@CurrentUser UserContext me) {
        return threadService.myThreads(me.id());
    }

    @GetMapping("/threads/{threadId}/members")
    public List<MemberResponse> members(@PathVariable Long threadId) {
        return threadService.members(threadId);
    }

    @GetMapping("/approvals/pending")
    public List<ApprovalResponse> pendingApprovals(@CurrentUser UserContext me) {
        return membershipService.pendingApprovals(me.id());
    }

    @PostMapping("/threads/direct")
    public ThreadResponse startDirect(@CurrentUser UserContext me,
                                      @RequestBody @Valid CreateDirectThreadRequest request) {
        return threadService.startDirectConversation(me.id(), request);
    }

    @PostMapping("/threads/groups")
    public ThreadResponse createGroup(@CurrentUser UserContext me,
                                      @RequestBody @Valid CreateGroupRequest request) {
        return threadService.createGroup(me.id(), request);
    }
}