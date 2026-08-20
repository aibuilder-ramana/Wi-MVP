package com.wi.backend.chat.repository;
import com.wi.backend.chat.entity.ApprovalRequest;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.Optional;

public interface ApprovalRequestRepository extends JpaRepository<ApprovalRequest, Long> {

    Optional<ApprovalRequest> findByThreadIdAndCandidateIdAndStatus(
            Long threadId, Long candidateId, ApprovalRequest.Status status);

    List<ApprovalRequest> findByCandidateIdAndStatus(Long candidateId, ApprovalRequest.Status status);
}