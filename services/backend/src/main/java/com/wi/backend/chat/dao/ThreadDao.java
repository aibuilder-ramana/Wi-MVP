package com.wi.backend.chat.dao;

import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.ThreadMember;
import com.wi.backend.user.entity.User;
import com.wi.backend.chat.repository.ChatThreadRepository;
import com.wi.backend.chat.repository.ThreadMemberRepository;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;

@Repository
public class ThreadDao {

    private final ChatThreadRepository threadRepository;
    private final ThreadMemberRepository memberRepository;

    public ThreadDao(ChatThreadRepository threadRepository, ThreadMemberRepository memberRepository) {
        this.threadRepository = threadRepository;
        this.memberRepository = memberRepository;
    }

    @Transactional
    public ChatThread create(ChatThread.Kind kind, String title, User createdBy) {
        return threadRepository.save(new ChatThread(kind, title, createdBy));
    }

    public ChatThread getById(Long id) {
        return threadRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Thread not found: " + id));
    }

    @Transactional
    public ThreadMember addMember(ChatThread thread, User user, ThreadMember.Status status,
                                  boolean canAddMembers) {
        return addMemberWithJoinedAt(thread, user, status, canAddMembers, Instant.now());
    }

    @Transactional
    public ThreadMember addMemberWithJoinedAt(ChatThread thread, User user, ThreadMember.Status status,
                                              boolean canAddMembers, Instant joinedAt) {
        Optional<ThreadMember> existing = memberRepository.findByThreadIdAndUserId(
                thread.getId(), user.getId());
        if (existing.isPresent()) {
            ThreadMember member = existing.get();
            if (member.getStatus() == ThreadMember.Status.REMOVED
                    || member.getStatus() == ThreadMember.Status.LEFT) {
                throw new IllegalArgumentException(
                        "This user can no longer join this thread");
            }
            if (member.getStatus() == ThreadMember.Status.PENDING_APPROVAL
                    && status == ThreadMember.Status.ACCEPTED) {
                member.setStatus(ThreadMember.Status.ACCEPTED);
                return memberRepository.save(member);
            }
            throw new IllegalArgumentException("User is already a member of this thread");
        }
        return memberRepository.save(new ThreadMember(thread, user, status, canAddMembers));
    }

    public Optional<ThreadMember> getMembership(Long threadId, Long userId) {
        return memberRepository.findByThreadIdAndUserId(threadId, userId);
    }

    public List<ThreadMember> getMembers(Long threadId) {
        return memberRepository.findByThreadId(threadId);
    }

    public java.util.List<ChatThread> getThreadsForUser(Long userId) {
        java.util.List<ThreadMember> memberships = new ArrayList<>();
        memberships.addAll(memberRepository.findByUserIdAndStatus(userId, ThreadMember.Status.ACCEPTED));
        memberships.addAll(memberRepository.findByUserIdAndStatus(userId, ThreadMember.Status.PENDING_APPROVAL));
        return memberships.stream().map(ThreadMember::getThread).distinct().toList();
    }

    @Transactional
    public void deleteAllMembers(Long threadId) {
        memberRepository.deleteByThreadId(threadId);
    }

    @Transactional
    public void delete(ChatThread thread) {
        threadRepository.delete(thread);
    }

    public long countAccepted(Long threadId) {
        return memberRepository.countByThreadIdAndStatus(threadId, ThreadMember.Status.ACCEPTED);
    }

    @Transactional
    public void updateStatus(ThreadMember member, ThreadMember.Status status) {
        member.setStatus(status);
        if (status == ThreadMember.Status.LEFT) {
            member.setLeftAt(Instant.now());
        }
        memberRepository.save(member);
    }
}