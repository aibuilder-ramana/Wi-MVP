package com.wi.backend.chat.dao;

import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.Invitation;
import com.wi.backend.user.entity.User;
import com.wi.backend.chat.repository.InvitationRepository;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

@Repository
public class InvitationDao {

    private final InvitationRepository repository;

    public InvitationDao(InvitationRepository repository) {
        this.repository = repository;
    }

    @Transactional
    public Invitation send(ChatThread thread, String inviteePhone, User invitedBy) {
        return repository.save(new Invitation(thread, inviteePhone, invitedBy));
    }

    public Optional<Invitation> findOpenForThread(ChatThread thread, String inviteePhone) {
        return repository.findByThreadIdAndInviteePhone(thread.getId(), inviteePhone)
                .filter(i -> i.getStatus() == Invitation.Status.SENT);
    }

    /** Is there already a pending direct-chat invitation from this creator to this phone? Used
     *  to reuse the existing thread instead of forking a new one every time "message them" is
     *  tapped again before the invitee has signed up. */
    public Optional<Invitation> findOpenDirectInvitation(Long invitedById, String inviteePhone) {
        return repository.findFirstByInvitedByIdAndInviteePhoneAndStatusAndThread_KindOrderByCreatedAtDesc(
                invitedById, inviteePhone, Invitation.Status.SENT, ChatThread.Kind.DIRECT);
    }

    public List<Invitation> listForPhone(String inviteePhone) {
        return repository.findByInviteePhone(inviteePhone);
    }

    @Transactional
    public void accept(Invitation invitation) {
        invitation.setStatus(Invitation.Status.ACCEPTED);
        invitation.setAcceptedAt(Instant.now());
        repository.save(invitation);
    }

    @Transactional
    public void deleteAllForThread(Long threadId) {
        repository.deleteByThreadId(threadId);
    }
}