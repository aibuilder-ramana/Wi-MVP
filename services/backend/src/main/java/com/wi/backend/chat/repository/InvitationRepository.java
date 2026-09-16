package com.wi.backend.chat.repository;
import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.Invitation;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Optional;

public interface InvitationRepository extends JpaRepository<Invitation, Long> {

    Optional<Invitation> findByThreadIdAndInviteePhone(Long threadId, String inviteePhone);

    List<Invitation> findByInviteePhone(String inviteePhone);

    Optional<Invitation> findFirstByInvitedByIdAndInviteePhoneAndStatusAndThread_KindOrderByCreatedAtDesc(
            Long invitedById, String inviteePhone, Invitation.Status status, ChatThread.Kind kind);

    @Modifying
    @Transactional
    void deleteByThreadId(Long threadId);
}