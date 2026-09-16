package com.wi.backend.chat.dao;

import com.wi.backend.chat.entity.ApprovalRequest;
import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.user.entity.User;
import com.wi.backend.chat.repository.ApprovalRequestRepository;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

@Repository
public class ApprovalDao {

    private final ApprovalRequestRepository repository;

    public ApprovalDao(ApprovalRequestRepository repository) {
        this.repository = repository;
    }

    @Transactional
    public ApprovalRequest request(ChatThread thread, User candidate, User requestedBy) {
        return repository.save(new ApprovalRequest(thread, candidate, requestedBy));
    }

    public Optional<ApprovalRequest> findOpen(ChatThread thread, User candidate) {
        return repository.findByThreadIdAndCandidateIdAndStatus(
                thread.getId(), candidate.getId(), ApprovalRequest.Status.PENDING);
    }

    public List<ApprovalRequest> listOpenForUser(User candidate) {
        return repository.findByCandidateIdAndStatus(candidate.getId(), ApprovalRequest.Status.PENDING);
    }

    @Transactional
    public void decide(ApprovalRequest request, ApprovalRequest.Status decision) {
        request.setStatus(decision);
        request.setDecidedAt(Instant.now());
        repository.save(request);
    }

    @Transactional
    public void deleteAllForThread(Long threadId) {
        repository.deleteByThreadId(threadId);
    }
}