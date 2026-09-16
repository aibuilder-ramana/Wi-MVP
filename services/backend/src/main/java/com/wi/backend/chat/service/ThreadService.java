package com.wi.backend.chat.service;

import com.wi.backend.chat.dao.ApprovalDao;
import com.wi.backend.chat.dao.InvitationDao;
import com.wi.backend.chat.dao.MessageDao;
import com.wi.backend.chat.dao.VibeDao;
import com.wi.backend.user.dao.UserDao;
import com.wi.backend.chat.dao.ThreadDao;
import com.wi.backend.chat.dto.ChatDtos.MemberResponse;
import com.wi.backend.chat.dto.ChatDtos.ThreadResponse;
import com.wi.backend.chat.dto.RequestDtos.CreateDirectThreadRequest;
import com.wi.backend.chat.dto.RequestDtos.CreateGroupRequest;
import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.Invitation;
import com.wi.backend.chat.entity.Message;
import com.wi.backend.chat.entity.ThreadMember;
import com.wi.backend.user.entity.User;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;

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
    private final MessageDao messageDao;
    private final ApprovalDao approvalDao;
    private final VibeDao vibeDao;

    public ThreadService(UserDao userDao, ThreadDao threadDao, InvitationDao invitationDao, SmsInviteService smsInviteService,
                         MessageDao messageDao, ApprovalDao approvalDao, VibeDao vibeDao) {
        this.userDao = userDao;
        this.threadDao = threadDao;
        this.invitationDao = invitationDao;
        this.smsInviteService = smsInviteService;
        this.messageDao = messageDao;
        this.approvalDao = approvalDao;
        this.vibeDao = vibeDao;
    }

    /**
     * Direct conversation entry point from the flowchart:
     * - invitee already on Wi  -> added immediately, no approval needed
     * - not on Wi              -> send invitation (they sign up, accept, get added)
     */
    @Transactional
    public ThreadResponse startDirectConversation(Long creatorId, CreateDirectThreadRequest request) {
        User creator = userDao.getById(creatorId);
        // A device contact's number arrives in whatever format the phone's contacts app used
        // (no country code, dashes, spaces...) — normalize it to the same "+91..." shape every
        // registered user's phone is stored in, or an existing Wi user looks like a stranger.
        String inviteePhone = com.wi.backend.user.PhoneUtils.normalize(request.inviteePhone());

        // Messaging your own number is a "notes to self" thread, not a DIRECT chat between two
        // people — DIRECT's dedup/display logic (findExistingDirectThread, otherMemberName) all
        // assume exactly one OTHER person, which breaks down when that other person is also you
        // (findExistingDirectThread(id, id) would match ANY thread you're a member of). Route it
        // to its own single-member Kind before any of that DIRECT-specific logic runs.
        if (inviteePhone.equals(creator.getPhone())) {
            java.util.Optional<ChatThread> existingSelf = threadDao.getThreadsForUser(creatorId).stream()
                    .filter(t -> t.getKind() == ChatThread.Kind.SELF)
                    .findFirst();
            if (existingSelf.isPresent()) {
                return toResponse(existingSelf.get(), creatorId);
            }
            ChatThread selfThread = threadDao.create(ChatThread.Kind.SELF, null, creator);
            threadDao.addMember(selfThread, creator, ThreadMember.Status.ACCEPTED, true);
            return toResponse(selfThread, creatorId);
        }

        // Reuse the existing direct thread with this person rather than forking a new,
        // history-less one every time "message them" is tapped again.
        if (userDao.existsByPhone(inviteePhone)) {
            User invitee = userDao.getByPhone(inviteePhone);
            java.util.Optional<ChatThread> existing = findExistingDirectThread(creatorId, invitee.getId());
            if (existing.isPresent()) {
                return toResponse(existing.get(), creatorId);
            }
        } else {
            // Same reuse idea for someone who hasn't signed up yet: without this, tapping
            // "message them" again before they join piles up a new empty thread + duplicate
            // Invitation every time, and when they finally do sign up,
            // MembershipService.acceptAllPendingInvitationsFor accepts every one of them at
            // once, leaving several duplicate "accepted" threads with the same person.
            java.util.Optional<Invitation> openInvite = invitationDao.findOpenDirectInvitation(creatorId, inviteePhone);
            if (openInvite.isPresent()) {
                return toResponse(openInvite.get().getThread(), creatorId);
            }
        }

        String title = request.title() != null && !request.title().trim().isEmpty() ? request.title().trim() : null;
        ChatThread thread = threadDao.create(ChatThread.Kind.DIRECT, title, creator);
        threadDao.addMember(thread, creator, ThreadMember.Status.ACCEPTED, true);

        if (userDao.existsByPhone(inviteePhone)) {
            User invitee = userDao.getByPhone(inviteePhone);
            threadDao.addMember(thread, invitee, ThreadMember.Status.ACCEPTED, false);
        } else {
            Invitation inv = invitationDao.send(thread, inviteePhone, creator);
            smsInviteService.sendDirectInvite(thread, inv, creator);
        }
        return toResponse(thread, creatorId);
    }

    private java.util.Optional<ChatThread> findExistingDirectThread(Long userId, Long otherUserId) {
        return threadDao.getThreadsForUser(userId).stream()
                .filter(t -> t.getKind() == ChatThread.Kind.DIRECT)
                .filter(t -> threadDao.getMembers(t.getId()).stream()
                        .anyMatch(m -> m.getUser().getId().equals(otherUserId)
                                && m.getStatus() == ThreadMember.Status.ACCEPTED))
                .findFirst();
    }

    /** Create a group chat with a hard limit of 8 accepted members. */
    @Transactional
    public ThreadResponse createGroup(Long creatorId, CreateGroupRequest request) {
        User creator = userDao.getById(creatorId);
        ChatThread thread = threadDao.create(ChatThread.Kind.GROUP, request.title(), creator);
        threadDao.addMember(thread, creator, ThreadMember.Status.ACCEPTED, true);

        for (String rawPhone : request.memberPhones()) {
            String inviteePhone = com.wi.backend.user.PhoneUtils.normalize(rawPhone);
            if (userDao.existsByPhone(inviteePhone)) {
                requireCanAdd(thread.getId());
                threadDao.addMember(thread, userDao.getByPhone(inviteePhone),
                        ThreadMember.Status.ACCEPTED, false);
            } else {
                Invitation inv = invitationDao.send(thread, inviteePhone, creator);
                smsInviteService.sendDirectInvite(thread, inv, creator);
            }
        }
        return toResponse(thread, creatorId);
    }

    private void requireCanAdd(Long threadId) {
        if (threadDao.countAccepted(threadId) >= GROUP_MAX_MEMBERS) {
            throw new IllegalArgumentException(
                    "Group limit reached: maximum " + GROUP_MAX_MEMBERS + " members per group");
        }
    }

    @Transactional(readOnly = true)
    public java.util.List<com.wi.backend.chat.dto.ChatDtos.ThreadResponse> myThreads(Long userId) {
        return threadDao.getThreadsForUser(userId).stream().map(t -> toResponse(t, userId)).toList();
    }

    /** A single thread by id — for a client that already knows which thread it wants (e.g.
     *  re-fetching an open conversation's detail), fetching the requester's entire thread list
     *  just to find one entry is wasted server work and payload for every such call. Same
     *  membership check as {@link #members}: only someone with a real relationship to the thread
     *  can look it up, not an arbitrary authenticated user guessing ids. */
    @Transactional(readOnly = true)
    public com.wi.backend.chat.dto.ChatDtos.ThreadResponse getThread(Long threadId, Long requesterId) {
        boolean allowed = threadDao.getMembership(threadId, requesterId)
                .map(m -> m.getStatus() == ThreadMember.Status.ACCEPTED || m.getStatus() == ThreadMember.Status.PENDING_APPROVAL)
                .orElse(false);
        if (!allowed) {
            throw new IllegalArgumentException("Not a member of thread " + threadId);
        }
        return toResponse(threadDao.getById(threadId), requesterId);
    }

    /** Only someone with SOME relationship to the thread (accepted, or deciding a pending
     *  approval) can see its roster — not an arbitrary authenticated user guessing thread ids. */
    @Transactional(readOnly = true)
    public java.util.List<com.wi.backend.chat.dto.ChatDtos.MemberResponse> members(Long threadId, Long requesterId) {
        boolean allowed = threadDao.getMembership(threadId, requesterId)
                .map(m -> m.getStatus() == ThreadMember.Status.ACCEPTED || m.getStatus() == ThreadMember.Status.PENDING_APPROVAL)
                .orElse(false);
        if (!allowed) {
            throw new IllegalArgumentException("Not a member of thread " + threadId);
        }
        return threadDao.getMembers(threadId).stream()
                .map(m -> new com.wi.backend.chat.dto.ChatDtos.MemberResponse(m.getId(), m.getUser().getId(),
                        m.getUser().getDisplayName(), m.getUser().getPhone(),
                        m.getStatus().name(), m.isCanAddMembers(), m.getJoinedAt().toString(),
                        m.getUser().getLastActiveAt()))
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
        // Clear everything that FKs to this thread before deleting it, in an order that avoids
        // constraint violations. Vibe posts are unlinked (not deleted) so their own history/
        // recommendations survive the group they built being deleted.
        messageDao.deleteAllForThread(threadId);
        invitationDao.deleteAllForThread(threadId);
        approvalDao.deleteAllForThread(threadId);
        vibeDao.unlinkThread(threadId);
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
        return toResponse(thread, actorId);
    }

    private ThreadResponse toResponse(ChatThread thread, Long requesterId) {
        java.util.List<ThreadMember> otherMembers = threadDao.getMembers(thread.getId()).stream()
                .filter(m -> m.getStatus() == ThreadMember.Status.ACCEPTED)
                .filter(m -> !m.getUser().getId().equals(requesterId))
                .toList();
        String otherMemberName = null;
        if (thread.getKind() == ChatThread.Kind.DIRECT) {
            otherMemberName = otherMembers.stream().findFirst().map(m -> m.getUser().getDisplayName()).orElse(null);
        }
        java.util.List<String> memberNames = otherMembers.stream().map(m -> m.getUser().getDisplayName()).toList();
        java.util.Optional<Message> lastMessage = messageDao.getLastMessage(thread.getId());
        String lastMessageBody = lastMessage.map(Message::getBody).orElse(null);
        String lastMessageSenderName = lastMessage.map(m -> m.getSender().getDisplayName()).orElse(null);
        Instant lastMessageAt = lastMessage.map(Message::getSentAt).orElse(null);
        boolean lastMessageEncrypted = lastMessage.map(Message::isEncrypted).orElse(false);
        long messageCount = messageDao.countForThread(thread.getId());
        return new ThreadResponse(thread.getId(), thread.getKind().name(), thread.getTitle(),
                thread.getCreatedBy().getId(), threadDao.countAccepted(thread.getId()),
                otherMemberName, memberNames, messageCount, lastMessageBody, lastMessageSenderName, lastMessageAt,
                lastMessageEncrypted);
    }
}