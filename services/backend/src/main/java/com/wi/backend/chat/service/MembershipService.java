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
     * thread they were invited to. Each invitation is resolved independently — one
     * that can't be honored (group full, or this specific thread previously removed
     * them) must not block the others from succeeding.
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
            acceptOneInvitation(invitation, invitee);
        }
        Invitation first = open.get(0);
        return new InvitationResponse(first.getId(), first.getThread().getId(),
                first.getInviteePhone(), first.getInvitedBy().getId(), first.getStatus().name());
    }

    /** Same per-invitation independence as {@link #acceptInvitation}, for a newly-verified user. */
    @Transactional
    public void acceptAllPendingInvitationsFor(User invitee) {
        for (Invitation invitation : invitationDao.listForPhone(invitee.getPhone())) {
            if (invitation.getStatus() == Invitation.Status.SENT) {
                acceptOneInvitation(invitation, invitee);
            }
        }
    }

    private void acceptOneInvitation(Invitation invitation, User invitee) {
        try {
            requireCanAdd(invitation.getThread().getId());
            invitationDao.accept(invitation);
            threadDao.addMember(invitation.getThread(), invitee, ThreadMember.Status.ACCEPTED, false);
            events.presenceChanged(invitation.getThread().getId(), invitee.getId(),
                    ThreadMember.Status.ACCEPTED.name());
        } catch (IllegalArgumentException ignored) {
            // Group full, or this invitee was previously removed/left this specific thread —
            // skip just this invitation, the others must still go through.
        }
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
        return toApprovalResponse(approval);
    }

    /** Pending approval requests for the current user — the "someone added you" list. */
    @Transactional(readOnly = true)
    public List<ApprovalResponse> pendingApprovalsFor(Long userId) {
        User candidate = userDao.getById(userId);
        return approvalDao.listOpenForUser(candidate).stream().map(this::toApprovalResponse).toList();
    }

    private ApprovalResponse toApprovalResponse(ApprovalRequest approval) {
        return new ApprovalResponse(approval.getId(), approval.getThread().getId(), approval.getThread().getTitle(),
                approval.getCandidate().getId(), approval.getRequestedBy().getId(),
                approval.getRequestedBy().getDisplayName(), approval.getStatus().name());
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

    /** Admin removes a member. */
    @Transactional
    public void removeMember(Long threadId, Long adminId, Long memberUserId) {
        requireAdmin(threadId, adminId);
        ThreadMember target = requireAcceptedMember(threadId, memberUserId);
        threadDao.updateStatus(target, ThreadMember.Status.REMOVED);
        events.presenceChanged(threadId, memberUserId, ThreadMember.Status.REMOVED.name());
        promoteAdminIfNoneLeft(threadId);
    }

    /** Member leaves permanently. */
    @Transactional
    public void leaveThread(Long threadId, Long userId) {
        ThreadMember member = requireAcceptedMember(threadId, userId);
        threadDao.updateStatus(member, ThreadMember.Status.LEFT);
        events.presenceChanged(threadId, userId, ThreadMember.Status.LEFT.name());
        promoteAdminIfNoneLeft(threadId);
    }

    /**
     * A thread must always have someone able to manage it. If the member who just left/was
     * removed was the last remaining admin, hand admin rights to the longest-standing remaining
     * accepted member instead of leaving the thread permanently unmanageable (no one left able
     * to add/remove members, rename it, or delete it).
     */
    private void promoteAdminIfNoneLeft(Long threadId) {
        List<ThreadMember> accepted = threadDao.getMembers(threadId).stream()
                .filter(m -> m.getStatus() == ThreadMember.Status.ACCEPTED)
                .toList();
        boolean hasAdmin = accepted.stream().anyMatch(ThreadMember::isCanAddMembers);
        if (!hasAdmin) {
            accepted.stream()
                    .min(java.util.Comparator.comparing(ThreadMember::getJoinedAt))
                    .ifPresent(threadDao::grantAdmin);
        }
    }

    private void requireCanAdd(Long threadId) {
        if (threadDao.countAccepted(threadId) >= ThreadService.GROUP_MAX_MEMBERS) {
            throw new IllegalArgumentException(
                    "Group limit reached: maximum " + ThreadService.GROUP_MAX_MEMBERS + " members per group");
        }
    }

    private ThreadMember requireAcceptedMember(Long threadId, Long userId) {
        return threadDao.getMembership(threadId, userId)
                .filter(m -> m.getStatus() == ThreadMember.Status.ACCEPTED)
                .orElseThrow(() -> new IllegalArgumentException(
                        "Not an accepted member of thread " + threadId));
    }

    private void requireAdmin(Long threadId, Long userId) {
        if (!requireAcceptedMember(threadId, userId).isCanAddMembers()) {
            throw new IllegalArgumentException("Only admins can add or remove members");
        }
    }
}