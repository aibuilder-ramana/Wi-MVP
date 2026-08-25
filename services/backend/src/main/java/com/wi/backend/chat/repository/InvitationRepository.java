package com.wi.backend.chat.repository;
import com.wi.backend.chat.entity.Invitation;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Optional;

public interface InvitationRepository extends JpaRepository<Invitation, Long> {

    Optional<Invitation> findByThreadIdAndInviteePhone(Long threadId, String inviteePhone);

    List<Invitation> findByInviteePhone(String inviteePhone);

    @Modifying
    @Transactional
    void deleteByThreadId(Long threadId);
}