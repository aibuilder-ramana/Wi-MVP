package com.wi.backend.chat.service;

import com.wi.backend.chat.dao.ApprovalDao;
import com.wi.backend.chat.dao.InvitationDao;
import com.wi.backend.chat.dao.ThreadDao;
import com.wi.backend.user.dao.UserDao;
import com.wi.backend.chat.dao.VibeDao;
import com.wi.backend.vibe.dto.VibeDtos.CreateVibeRequest;
import com.wi.backend.vibe.dto.VibeDtos.RecommendationResponse;
import com.wi.backend.vibe.dto.VibeDtos.VibeDecisionRequest;
import com.wi.backend.vibe.dto.VibeDtos.VibeResponse;
import com.wi.backend.chat.dto.RequestDtos.InviteRequest;
import com.wi.backend.chat.entity.ApprovalRequest;
import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.Recommendation;
import com.wi.backend.chat.entity.ThreadMember;
import com.wi.backend.user.entity.User;
import com.wi.backend.chat.entity.VibePost;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@Service
public class VibeService {

    private final UserDao userDao;
    private final ThreadDao threadDao;
    private final VibeDao vibeDao;
    private final ApprovalDao approvalDao;
    private final InvitationDao invitationDao;

    public VibeService(UserDao userDao, ThreadDao threadDao, VibeDao vibeDao,
                       ApprovalDao approvalDao, InvitationDao invitationDao) {
        this.userDao = userDao;
        this.threadDao = threadDao;
        this.vibeDao = vibeDao;
        this.approvalDao = approvalDao;
        this.invitationDao = invitationDao;
    }

    /** Describe a topic -> Wi starts building a recommendable list of people. */
    @Transactional
    public VibeResponse create(Long creatorId, CreateVibeRequest request) {
        User creator = userDao.getById(creatorId);
        VibePost vibe = vibeDao.createVibe(request.topic(), request.description(), creator);
        return toVibeResponse(vibe);
    }

    public List<RecommendationResponse> recommendations(Long vibeId) {
        return vibeDao.listRecommendations(vibeId).stream()
                .map(this::toRecommendationResponse).toList();
    }

    /**
     * Refine the list. action = "add" (add a person by Wi user id) |
     * "remove" (drop a recommendation by its id) | "done" (finalize).
     */
    @Transactional
    public VibeResponse decide(Long vibeId, Long actorId, VibeDecisionRequest request) {
        VibePost vibe = vibeDao.getVibe(vibeId);
        User actor = userDao.getById(actorId);
        switch (request.action()) {
            case "add" -> {
                User person = userDao.getById(request.personId());
                vibeDao.recommend(vibe, person, 0.5);
                return toVibeResponse(vibe);
            }
            case "remove" -> {
                vibeDao.listRecommendations(vibeId).stream()
                        .filter(r -> r.getId().equals(request.personId()))
                        .findFirst()
                        .ifPresent(r -> vibeDao.setRecommendationState(r, Recommendation.State.REMOVED));
                return toVibeResponse(vibe);
            }
            case "done" -> vibeDao.markBuilding(vibe);
            default -> throw new IllegalArgumentException("Unknown action: " + request.action());
        }

        ChatThread thread = threadDao.create(ChatThread.Kind.VIBE, vibe.getTopic(), actor);
        threadDao.addMember(thread, actor, ThreadMember.Status.ACCEPTED, true);
        for (Recommendation recommendation : vibeDao.listRecommendations(vibeId)) {
            if (recommendation.getState() == Recommendation.State.REMOVED) {
                continue;
            }
            User person = recommendation.getSuggestedUser();
            threadDao.addMember(thread, person, ThreadMember.Status.PENDING_APPROVAL, false);
            approvalDao.request(thread, person, actor);
        }
        vibeDao.markDone(vibe, thread);
        return toVibeResponse(vibe);
    }

    /**
     * Add someone by phone to an existing vibe's thread:
     * - already on Wi -> approval request (pending until they approve)
     * - not on Wi    -> invite them once they sign up (see MembershipService)
     */
    @Transactional
    public void inviteByPhone(Long vibeId, Long invitedById, InviteRequest request) {
        VibePost vibe = vibeDao.getVibe(vibeId);
        ChatThread thread = vibe.getThread();
        if (thread == null) {
            throw new IllegalArgumentException("Vibe " + vibeId + " has no group yet — finish building it first");
        }
        User actor = userDao.getById(invitedById);
        String inviteePhone = com.wi.backend.user.PhoneUtils.normalize(request.inviteePhone());
        if (userDao.existsByPhone(inviteePhone)) {
            User person = userDao.getByPhone(inviteePhone);
            threadDao.addMember(thread, person, ThreadMember.Status.PENDING_APPROVAL, false);
            approvalDao.request(thread, person, actor);
        } else {
            invitationDao.send(thread, inviteePhone, actor);
        }
    }

    private VibeResponse toVibeResponse(VibePost vibe) {
        return new VibeResponse(vibe.getId(), vibe.getTopic(), vibe.getDescription(),
                vibe.getCreatedBy().getId(),
                vibe.getStatus().name(),
                vibe.getThread() != null ? vibe.getThread().getId() : null);
    }

    private RecommendationResponse toRecommendationResponse(Recommendation recommendation) {
        return new RecommendationResponse(recommendation.getId(),
                recommendation.getVibePost().getId(),
                recommendation.getSuggestedUser().getId(),
                recommendation.getScore(),
                recommendation.getState().name());
    }
}