package com.wi.backend.chat.service;

import com.wi.backend.chat.dao.ApprovalDao;
import com.wi.backend.chat.dao.InvitationDao;
import com.wi.backend.chat.dao.MessageDao;
import com.wi.backend.chat.entity.Message;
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

import java.util.List;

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
    private final MessageDao messageDao;
    private final ApprovalDao approvalDao;

    public ThreadService(UserDao userDao, ThreadDao threadDao, InvitationDao invitationDao,
                         MessageDao messageDao, ApprovalDao approvalDao) {
        this.userDao = userDao;
        this.threadDao = threadDao;
        this.invitationDao = invitationDao;
        this.messageDao = messageDao;
        this.approvalDao = approvalDao;
    }

    /**
     * Direct conversation entry point from the flowchart:
     * - invitee already on Wi  -> added immediately, no approval needed
     * - not on Wi              -> send invitation (they sign up, accept, get added)
     */
    @Transactional
    public ThreadResponse startDirectConversation(Long creatorId, CreateDirectThreadRequest request) {
        User creator = userDao.getById(creatorId);
        ChatThread thread = threadDao.create(ChatThread.Kind.DIRECT, null, creator);
        threadDao.addMember(thread, creator, ThreadMember.Status.ACCEPTED, true);

        if (userDao.existsByPhone(request.inviteePhone())) {
            User invitee = userDao.getByPhone(request.inviteePhone());
            threadDao.addMember(thread, invitee, ThreadMember.Status.ACCEPTED, false);
        } else {
            invitationDao.send(thread, request.inviteePhone(), creator);
        }
        return toResponse(thread);
    }

    /** Create a group chat with a hard limit of 8 accepted members.
     *  With approveFirst, Wi users become pending members (approval request),
     *  matching the vibe flow's opt-in semantics. */
    @Transactional
    public ThreadResponse createGroup(Long creatorId, CreateGroupRequest request) {
        User creator = userDao.getById(creatorId);
        ChatThread thread = threadDao.create(ChatThread.Kind.GROUP, request.title(), creator);
        threadDao.addMember(thread, creator, ThreadMember.Status.ACCEPTED, true);

        for (String inviteePhone : request.memberPhones()) {
            if (userDao.existsByPhone(inviteePhone)) {
                requireCanAdd(thread.getId());
                User person = userDao.getByPhone(inviteePhone);
                if (request.approveFirst()) {
                    threadDao.addMember(thread, person, ThreadMember.Status.PENDING_APPROVAL, false);
                    approvalDao.request(thread, person, creator);
                } else {
                    threadDao.addMember(thread, person, ThreadMember.Status.ACCEPTED, false);
                }
            } else {
                invitationDao.send(thread, inviteePhone, creator);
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

    /** All threads the user belongs to (accepted or awaiting approval). */
    @Transactional(readOnly = true)
    public List<ThreadResponse> myThreads(Long userId) {
        return threadDao.getThreadsForUser(userId).stream()
                .map(this::toResponse)
                .toList();
    }

    /** Every membership of a thread with the member's name and phone. */
    @Transactional(readOnly = true)
    public List<MemberResponse> members(Long threadId) {
        ChatThread thread = threadDao.getById(threadId);
        return threadDao.getMembers(threadId).stream()
                .map(m -> new MemberResponse(m.getId(), m.getUser().getId(),
                        m.getUser().getDisplayName(), m.getUser().getPhone(),
                        m.getStatus().name(), m.isCanAddMembers(), m.getJoinedAt()))
                .toList();
    }

    private ThreadResponse toResponse(ChatThread thread) {
        Message last = messageDao.lastMessage(thread.getId()).orElse(null);
        return new ThreadResponse(thread.getId(), thread.getKind().name(), thread.getTitle(),
                thread.getCreatedBy().getId(), threadDao.countAccepted(thread.getId()),
                last == null ? null : last.getBody(),
                last == null ? null : last.getSender().getDisplayName(),
                last == null ? null : last.getSentAt());
    }
}