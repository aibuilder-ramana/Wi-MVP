package com.wi.backend.chat.controller;

import com.wi.backend.chat.dto.ChatDtos.ApprovalResponse;
import com.wi.backend.chat.dto.ChatDtos.InvitationResponse;
import com.wi.backend.chat.dto.RequestDtos.AddMemberRequest;
import com.wi.backend.chat.dto.RequestDtos.ApproveRequest;
import com.wi.backend.chat.dto.RequestDtos.InviteRequest;
import com.wi.backend.chat.service.MembershipService;
import com.wi.backend.user.web.CurrentUser;
import com.wi.backend.user.web.UserContext;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/threads/{threadId}")
public class MembershipController {

    private final MembershipService membershipService;

    public MembershipController(MembershipService membershipService) {
        this.membershipService = membershipService;
    }

    /** Invitee signs up & accepts -> added immediately. */
    @PostMapping("/invitations/accept")
    public InvitationResponse acceptInvitation(@PathVariable Long threadId,
                                               @RequestBody @Valid InviteRequest request) {
        return membershipService.acceptInvitation(request);
    }

    /** Invitee already on Wi -> they approve -> become a member. */
    @PostMapping("/approvals/decide")
    public ApprovalResponse decideApproval(@CurrentUser UserContext me,
                                           @PathVariable Long threadId,
                                           @RequestBody @Valid ApproveRequest request) {
        return membershipService.decideApproval(threadId, me.id(), request);
    }

    /** Admin adds a member anytime. */
    @PostMapping("/members")
    public void addMember(@CurrentUser UserContext me, @PathVariable Long threadId,
                          @RequestBody @Valid AddMemberRequest request) {
        membershipService.addMember(threadId, me.id(), request);
    }

    /** Admin invites someone not on Wi yet; the invite resolves on signup. */
    @PostMapping("/invitations")
    public InvitationResponse sendInvitation(@CurrentUser UserContext me,
                                             @PathVariable Long threadId,
                                             @RequestBody @Valid InviteRequest request) {
        return membershipService.sendInvitation(threadId, me.id(), request);
    }

    /** Admin removes a member. */
    @DeleteMapping("/members/{memberUserId}")
    public void removeMember(@CurrentUser UserContext me, @PathVariable Long threadId,
                             @PathVariable Long memberUserId) {
        membershipService.removeMember(threadId, me.id(), memberUserId);
    }

    /** Member leaves permanently. */
    @PostMapping("/leave")
    public void leave(@CurrentUser UserContext me, @PathVariable Long threadId) {
        membershipService.leaveThread(threadId, me.id());
    }
}