package com.wi.backend.chat.service;

import com.wi.backend.chat.dao.ApprovalDao;
import com.wi.backend.chat.dao.InvitationDao;
import com.wi.backend.chat.dao.ThreadDao;
import com.wi.backend.user.dao.UserDao;
import com.wi.backend.chat.dto.ChatDtos.ApprovalResponse;
import com.wi.backend.chat.dto.ChatDtos.InvitationResponse;
import com.wi.backend.chat.dto.RequestDtos.AddMemberRequest;
import com.wi.backend.chat.dto.RequestDtos.ApproveRequest;
import com.wi.backend.chat.dto.RequestDtos.InviteRequest;
import com.wi.backend.chat.entity.ApprovalRequest;
import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.Invitation;
import com.wi.backend.chat.entity.ThreadMember;
import com.wi.backend.user.entity.User;
import com.wi.backend.chat.websocket.ThreadEventsPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

/**
 * Like {@link ThreadService}, every path that turns a pending member into an
 * accepted one re-checks the 8-person group cap.
 */
@Service
public class MembershipService {

    private final UserDao userDao;
    private final ThreadDao threadDao;
    private final InvitationDao invitationDao;
    private final ApprovalDao approvalDao;
    private final ThreadEventsPublisher events;

    public MembershipService(UserDao userDao, ThreadDao threadDao,
                             InvitationDao invitationDao, ApprovalDao approvalDao,
                             ThreadEventsPublisher events) {
        this.userDao = userDao;
        this.threadDao = threadDao;
        this.invitationDao = invitationDao;
        this.approvalDao = approvalDao;
        this.events = events;
    }

    /**
     * Invitation flow: invitee signs up &amp; accepts -> added immediately to every
     * thread they were invited to.
     */
    @Transactional
    public InvitationResponse acceptInvitation(InviteRequest request) {
        User invitee = userDao.findByPhoneOrCreate(request.inviteePhone(), request.inviteePhone());
        List<Invitation> open = invitationDao.listForPhone(invitee.getPhone()).stream()
                .filter(i -> i.getStatus() == Invitation.Status.SENT)
                .toList();
        if (open.isEmpty()) {
            throw new IllegalArgumentException("No open invitation for " + request.inviteePhone());
        }
        for (Invitation invitation : open) {
            requireCanAdd(invitation.getThread().getId());
            invitationDao.accept(invitation);
            threadDao.addMember(invitation.getThread(), invitee, ThreadMember.Status.ACCEPTED, false);
            events.presenceChanged(invitation.getThread().getId(), invitee.getId(),
                    ThreadMember.Status.ACCEPTED.name());
        }
        Invitation first = open.get(0);
        return new InvitationResponse(first.getId(), first.getThread().getId(),
                first.getInviteePhone(), first.getInvitedBy().getId(), first.getStatus().name());
    }

    /**
     * Vibe flow: invitee is already on Wi -> approval request -> when the invitee
     * approves, they become an accepted member and see full history.
     */
    @Transactional
    public ApprovalResponse decideApproval(Long threadId, Long candidateId, ApproveRequest request) {
        User candidate = userDao.getById(candidateId);
        ChatThread thread = threadDao.getById(threadId);
        ApprovalRequest approval = approvalDao.findOpen(thread, candidate)
                .orElseThrow(() -> new IllegalArgumentException("No pending approval for this user"));
        approvalDao.decide(approval, request.approve()
                ? ApprovalRequest.Status.APPROVED
                : ApprovalRequest.Status.REJECTED);
        if (request.approve()) {
            requireCanAdd(threadId);
            threadDao.addMember(thread, candidate, ThreadMember.Status.ACCEPTED, false);
        } else {
            threadDao.getMembership(threadId, candidate.getId())
                    .ifPresent(m -> threadDao.updateStatus(m, ThreadMember.Status.REMOVED));
        }
        events.presenceChanged(threadId, candidate.getId(),
                request.approve() ? ThreadMember.Status.ACCEPTED.name() : ThreadMember.Status.REMOVED.name());
        return new ApprovalResponse(approval.getId(), thread.getId(), thread.getTitle(),
                candidate.getId(), approval.getRequestedBy().getId(),
                approval.getRequestedBy().getDisplayName(), approval.getStatus().name());
    }

    /** Approval requests awaiting this user, with the thread title and requester name. */
    @Transactional(readOnly = true)
    public List<ApprovalResponse> pendingApprovals(Long candidateId) {
        User candidate = userDao.getById(candidateId);
        return approvalDao.listOpenForUser(candidate).stream()
                .map(a -> new ApprovalResponse(a.getId(), a.getThread().getId(),
                        a.getThread().getTitle(), a.getCandidate().getId(),
                        a.getRequestedBy().getId(), a.getRequestedBy().getDisplayName(),
                        a.getStatus().name()))
                .toList();
    }

    /** Admin adds a member anytime. */
    @Transactional
    public void addMember(Long threadId, Long adminId, AddMemberRequest request) {
        requireAdmin(threadId, adminId);
        ChatThread thread = threadDao.getById(threadId);
        User newUser = userDao.getById(request.newUserId());
        requireCanAdd(threadId);
        threadDao.addMember(thread, newUser, ThreadMember.Status.ACCEPTED, false);
        events.presenceChanged(threadId, newUser.getId(), ThreadMember.Status.ACCEPTED.name());
    }

    /**
     * Invite someone who is not on Wi yet: they get an open invitation that
     * is honoured when they sign up (see {@link #acceptInvitation}).
     */
    @Transactional
    public InvitationResponse sendInvitation(Long threadId, Long actorId, InviteRequest request) {
        requireAdmin(threadId, actorId);
        ChatThread thread = threadDao.getById(threadId);
        if (userDao.existsByPhone(request.inviteePhone())) {
            throw new IllegalArgumentException(
                    request.inviteePhone() + " is already on Wi — add them directly");
        }
        Invitation invitation = invitationDao.findOpenForThread(thread, request.inviteePhone())
                .orElseGet(() -> invitationDao.send(thread, request.inviteePhone(),
                        userDao.getById(actorId)));
        return new InvitationResponse(invitation.getId(), thread.getId(), request.inviteePhone(),
                actorId, invitation.getStatus().name());
    }

    /**
     * Admin removes a member — accepted or still pending (withdrawing an
     * invite). Re-removing someone who already left is an error.
     */
    @Transactional
    public void removeMember(Long threadId, Long adminId, Long memberUserId) {
        requireAdmin(threadId, adminId);
        ThreadMember target = threadDao.getMembership(threadId, memberUserId)
                .orElseThrow(() -> new IllegalArgumentException("Not a member of thread " + threadId));
        if (target.getStatus() == ThreadMember.Status.REMOVED
                || target.getStatus() == ThreadMember.Status.LEFT) {
            throw new IllegalArgumentException("This member already left the thread");
        }
        threadDao.updateStatus(target, ThreadMember.Status.REMOVED);
        events.presenceChanged(threadId, memberUserId, ThreadMember.Status.REMOVED.name());
    }

    /** Member leaves permanently. */
    @Transactional
    public void leaveThread(Long threadId, Long userId) {
        ThreadMember member = threadDao.getMembership(threadId, userId)
                .filter(m -> m.getStatus() == ThreadMember.Status.ACCEPTED)
                .orElseThrow(() -> new IllegalArgumentException(
                        "Not an accepted member of thread " + threadId));
        threadDao.updateStatus(member, ThreadMember.Status.LEFT);
        events.presenceChanged(threadId, userId, ThreadMember.Status.LEFT.name());
    }

    private void requireCanAdd(Long threadId) {
        if (threadDao.countAccepted(threadId) >= ThreadService.GROUP_MAX_MEMBERS) {
            throw new IllegalArgumentException(
                    "Group limit reached: maximum " + ThreadService.GROUP_MAX_MEMBERS + " members per group");
        }
    }

    /** Adding/removing members is an admin (creator) action. */
    private void requireAdmin(Long threadId, Long userId) {
        threadDao.getMembership(threadId, userId)
                .filter(m -> m.getStatus() == ThreadMember.Status.ACCEPTED && m.isCanAddMembers())
                .orElseThrow(() -> new IllegalArgumentException(
                        "Only admins can change members of thread " + threadId));
    }
}