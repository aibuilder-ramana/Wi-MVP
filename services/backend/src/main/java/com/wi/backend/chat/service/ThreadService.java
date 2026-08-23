package com.wi.backend.chat.service;

import com.wi.backend.chat.dao.InvitationDao;
import com.wi.backend.user.dao.UserDao;
import com.wi.backend.chat.dao.ThreadDao;
import com.wi.backend.chat.dto.ChatDtos.MemberResponse;
import com.wi.backend.chat.dto.ChatDtos.ThreadResponse;
import com.wi.backend.chat.dto.RequestDtos.CreateDirectThreadRequest;
import com.wi.backend.chat.dto.RequestDtos.CreateGroupRequest;
import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.Invitation;
import com.wi.backend.chat.entity.ThreadMember;
import com.wi.backend.user.entity.User;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * Group chats are hard-capped at 8 accepted members (creator + up to 7
 * others). People who are not on Wi yet are invited and only count once they
 * accept, so the cap is re-checked at every point that turns a pending
 * invitation into an accepted member.
 */
@Service
public class ThreadService {

    public static final int GROUP_MAX_MEMBERS = 8;

    private final UserDao userDao;
    private final ThreadDao threadDao;
    private final InvitationDao invitationDao;
    private final SmsInviteService smsInviteService;

    public ThreadService(UserDao userDao, ThreadDao threadDao, InvitationDao invitationDao, SmsInviteService smsInviteService) {
        this.userDao = userDao;
        this.threadDao = threadDao;
        this.invitationDao = invitationDao;
        this.smsInviteService = smsInviteService;
    }

    /**
     * Direct conversation entry point from the flowchart:
     * - invitee already on Wi  -> added immediately, no approval needed
     * - not on Wi              -> send invitation (they sign up, accept, get added)
     */
    @Transactional
    public ThreadResponse startDirectConversation(Long creatorId, CreateDirectThreadRequest request) {
        User creator = userDao.getById(creatorId);
        String title = request.title() != null && !request.title().trim().isEmpty() ? request.title().trim() : null;
        ChatThread thread = threadDao.create(ChatThread.Kind.DIRECT, title, creator);
        threadDao.addMember(thread, creator, ThreadMember.Status.ACCEPTED, true);

        if (userDao.existsByPhone(request.inviteePhone())) {
            User invitee = userDao.getByPhone(request.inviteePhone());
            threadDao.addMember(thread, invitee, ThreadMember.Status.ACCEPTED, false);
        } else {
            Invitation inv = invitationDao.send(thread, request.inviteePhone(), creator);
            smsInviteService.sendDirectInvite(thread, inv, creator);
        }
        return toResponse(thread);
    }

    /** Create a group chat with a hard limit of 8 accepted members. */
    @Transactional
    public ThreadResponse createGroup(Long creatorId, CreateGroupRequest request) {
        User creator = userDao.getById(creatorId);
        ChatThread thread = threadDao.create(ChatThread.Kind.GROUP, request.title(), creator);
        threadDao.addMember(thread, creator, ThreadMember.Status.ACCEPTED, true);

        for (String inviteePhone : request.memberPhones()) {
            if (userDao.existsByPhone(inviteePhone)) {
                requireCanAdd(thread.getId());
                threadDao.addMember(thread, userDao.getByPhone(inviteePhone),
                        ThreadMember.Status.ACCEPTED, false);
            } else {
                Invitation inv = invitationDao.send(thread, inviteePhone, creator);
                smsInviteService.sendDirectInvite(thread, inv, creator);
            }
        }
        return toResponse(thread);
    }

    private void requireCanAdd(Long threadId) {
        if (threadDao.countAccepted(threadId) >= GROUP_MAX_MEMBERS) {
            throw new IllegalArgumentException(
                    "Group limit reached: maximum " + GROUP_MAX_MEMBERS + " members per group");
        }
    }

    @Transactional(readOnly = true)
    public java.util.List<com.wi.backend.chat.dto.ChatDtos.ThreadResponse> myThreads(Long userId) {
        return threadDao.getThreadsForUser(userId).stream().map(this::toResponse).toList();
    }

    @Transactional(readOnly = true)
    public java.util.List<com.wi.backend.chat.dto.ChatDtos.MemberResponse> members(Long threadId) {
        return threadDao.getMembers(threadId).stream()
                .map(m -> new com.wi.backend.chat.dto.ChatDtos.MemberResponse(m.getId(), m.getUser().getId(),
                        m.getUser().getDisplayName(), m.getUser().getPhone(),
                        m.getStatus().name(), m.isCanAddMembers(), m.getJoinedAt().toString()))
                .toList();
    }

    @Transactional
    public void deleteThread(Long threadId, Long actorId) {
        ChatThread thread = threadDao.getById(threadId);
        ThreadMember actor = threadDao.getMembership(threadId, actorId)
                .orElseThrow(() -> new IllegalArgumentException("Not a member"));
        if (!actor.isCanAddMembers()) {
            throw new IllegalArgumentException("Only admins can delete the group");
        }
        // Delete members first to avoid FK constraint, then thread (invitations/messages cascade via orphanRemoval or manual)
        threadDao.deleteAllMembers(threadId);
        threadDao.delete(thread);
    }

    @Transactional
    public ThreadResponse updateTitle(Long threadId, Long actorId, String newTitle) {
        ChatThread thread = threadDao.getById(threadId);
        ThreadMember actor = threadDao.getMembership(threadId, actorId)
                .orElseThrow(() -> new IllegalArgumentException("Not a member"));
        if (!actor.isCanAddMembers()) {
            throw new IllegalArgumentException("Only admins can edit title");
        }
        thread.setTitle(newTitle);
        // JPA will flush on commit
        return toResponse(thread);
    }

    private ThreadResponse toResponse(ChatThread thread) {
        return new ThreadResponse(thread.getId(), thread.getKind().name(), thread.getTitle(),
                thread.getCreatedBy().getId(), threadDao.countAccepted(thread.getId()));
    }
}