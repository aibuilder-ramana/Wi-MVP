package com.wi.backend.chat.repository;
import com.wi.backend.chat.entity.Invitation;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.Optional;

public interface InvitationRepository extends JpaRepository<Invitation, Long> {

    Optional<Invitation> findByThreadIdAndInviteePhone(Long threadId, String inviteePhone);

    List<Invitation> findByInviteePhone(String inviteePhone);
}