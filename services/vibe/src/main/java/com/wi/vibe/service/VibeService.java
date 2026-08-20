package com.wi.vibe.service;

import com.wi.vibe.dao.VibeDao;
import com.wi.vibe.dto.RequestDtos.CreateVibeRequest;
import com.wi.vibe.dto.RequestDtos.InviteRequest;
import com.wi.vibe.dto.RequestDtos.VibeDecisionRequest;
import com.wi.vibe.dto.VibeDtos.RecommendationResponse;
import com.wi.vibe.dto.VibeDtos.ThreadDto;
import com.wi.vibe.dto.VibeDtos.UserDto;
import com.wi.vibe.dto.VibeDtos.VibeResponse;
import com.wi.vibe.entity.Recommendation;
import com.wi.vibe.entity.VibePost;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/**
 * Vibe flow: describe -> (add/remove people) -> done, which asks the chat
 * backend to materialize the group thread (approve-first so invitees on Wi see
 * a pending request).
 */
@Service
public class VibeService {

    private final VibeDao vibeDao;
    private final ChatGateway chat;

    public VibeService(VibeDao vibeDao, ChatGateway chat) {
        this.vibeDao = vibeDao;
        this.chat = chat;
    }

    @Transactional
    public VibeResponse create(Long creatorId, CreateVibeRequest request) {
        chat.user(creatorId);
        VibePost vibe = vibeDao.createVibe(request.topic(), request.description(), creatorId);
        return toVibeResponse(vibe);
    }

    @Transactional
    public List<RecommendationResponse> recommendations(Long vibeId) {
        VibePost vibe = vibeDao.getVibe(vibeId);
        List<Recommendation> existing = vibeDao.listRecommendations(vibeId);
        if (existing.isEmpty() && vibe.getStatus() == VibePost.Status.DRAFT) {
            // A fresh vibe starts with the whole circle suggested (baseline
            // 50% fit); the creator refines from there.
            for (UserDto person : chat.users()) {
                if (person.id().equals(vibe.getCreatedBy())) {
                    continue;
                }
                vibeDao.recommend(vibe, person.id(), person.displayName(), person.phone(), 0.5);
            }
            existing = vibeDao.listRecommendations(vibeId);
        }
        return existing.stream()
                .filter(r -> r.getState() != Recommendation.State.REMOVED)
                .map(this::toRecommendationResponse).toList();
    }

    /**
     * Refine the list. action = "add" (a Wi user id) | "remove" (a
     * recommendation id) | "done" (finalize into a group thread).
     */
    @Transactional
    public VibeResponse decide(Long vibeId, Long actorId, VibeDecisionRequest request) {
        VibePost vibe = vibeDao.getVibe(vibeId);
        switch (request.action()) {
            case "add" -> {
                if (request.personId() == null) {
                    throw new IllegalArgumentException("add requires personId");
                }
                UserDto person = chat.user(request.personId());
                boolean already = vibeDao.listRecommendations(vibeId).stream()
                        .anyMatch(r -> person.id().equals(r.getPersonId())
                                && r.getState() != Recommendation.State.REMOVED);
                if (!already) {
                    vibeDao.recommend(vibe, person.id(), person.displayName(), person.phone(), 0.5);
                }
            }
            case "remove" -> {
                vibeDao.listRecommendations(vibeId).stream()
                        .filter(r -> r.getId().equals(request.personId()))
                        .findFirst()
                        .ifPresent(r -> vibeDao.setRecommendationState(r, Recommendation.State.REMOVED));
            }
            case "done" -> finish(vibe, actorId);
            default -> throw new IllegalArgumentException("Unknown action: " + request.action());
        }
        return toVibeResponse(vibe);
    }

    /** Hold an invite for someone not on Wi yet; sent to chat when the group is finalized. */
    @Transactional
    public void inviteByPhone(Long vibeId, Long invitedById, InviteRequest request) {
        VibePost vibe = vibeDao.getVibe(vibeId);
        chat.user(invitedById);
        vibeDao.recommend(vibe, null, null, request.inviteePhone(), 0.0);
    }

    private void finish(VibePost vibe, Long actorId) {
        if (vibe.getThreadId() != null) {
            return;
        }
        Set<String> phones = new LinkedHashSet<>();
        for (Recommendation recommendation : vibeDao.listRecommendations(vibe.getId())) {
            if (recommendation.getState() == Recommendation.State.REMOVED) {
                continue;
            }
            if (recommendation.getPersonId() != null
                    && recommendation.getPersonId().equals(actorId)) {
                continue;
            }
            if (recommendation.getPhone() != null && !recommendation.getPhone().isBlank()) {
                phones.add(recommendation.getPhone());
            }
        }
        vibeDao.markBuilding(vibe);
        ThreadDto thread = chat.createGroup(actorId, vibe.getTopic(), new ArrayList<>(phones));
        vibeDao.markDone(vibe, thread.id());
    }

    private VibeResponse toVibeResponse(VibePost vibe) {
        return new VibeResponse(vibe.getId(), vibe.getTopic(), vibe.getDescription(),
                vibe.getCreatedBy(), vibe.getStatus().name(), vibe.getThreadId());
    }

    private RecommendationResponse toRecommendationResponse(Recommendation recommendation) {
        return new RecommendationResponse(recommendation.getId(),
                recommendation.getVibePost().getId(),
                recommendation.getPersonId(),
                recommendation.getDisplayName(),
                recommendation.getPhone(),
                recommendation.getScore(),
                recommendation.getState().name());
    }
}