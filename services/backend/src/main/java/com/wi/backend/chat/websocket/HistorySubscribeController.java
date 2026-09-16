package com.wi.backend.chat.websocket;

import com.wi.backend.chat.dto.ChatDtos.MessageResponse;
import com.wi.backend.chat.service.MessageService;
import com.wi.backend.chat.dao.ThreadDao;
import com.wi.backend.chat.entity.ThreadMember;
import com.wi.backend.user.web.StompAuthChannelInterceptor;
import org.springframework.messaging.simp.SimpMessageHeaderAccessor;
import org.springframework.messaging.simp.SimpMessageType;
import org.springframework.stereotype.Controller;

import java.security.Principal;
import org.springframework.messaging.simp.stomp.StompHeaderAccessor;

import java.util.List;

/**
 * When a client (re)connects and subscribes to /topic/threads/{id}/messages,
 * first send all older messages (history) then new live messages will follow
 * via ThreadEventsPublisher.messageCreated. Single server, so no complexity
 * like WhatsApp's multi-server fanout — just DB read on subscribe.
 * History is sent via REST fetch on openThread + via this STOMP subscribe reply.
 */
@Controller
public class HistorySubscribeController {

    private final MessageService messageService;
    private final ThreadDao threadDao;
    private final org.springframework.messaging.simp.SimpMessagingTemplate template;

    public HistorySubscribeController(MessageService messageService, ThreadDao threadDao, org.springframework.messaging.simp.SimpMessagingTemplate template) {
        this.messageService = messageService;
        this.threadDao = threadDao;
        this.template = template;
    }

    // For broker /topic subscriptions, listen for SessionSubscribeEvent and push history
    // only to the subscribing session (not broadcast to every other subscriber of the topic).
    @org.springframework.context.event.EventListener
    public void onSubscribe(org.springframework.web.socket.messaging.SessionSubscribeEvent event) {
        StompHeaderAccessor accessor = StompHeaderAccessor.wrap(event.getMessage());
        String dest = accessor.getDestination();
        if (dest == null || !dest.matches("/topic/threads/\\d+/messages")) return;
        try {
            Long threadId = Long.parseLong(dest.replaceAll(".*/(\\d+)/.*", "$1"));
            Principal principal = event.getUser();
            List<MessageResponse> history = historyBroker(threadId, principal, accessor);
            String sessionId = accessor.getSessionId();
            // convertAndSendToUser resolves against the *principal name* (the Wi user id set by
            // StompAuthChannelInterceptor), not a raw session id — passing sessionId as the user
            // argument (the previous bug) never matches any registered principal, so the push was
            // silently dropped. Scoping to this specific session (via the session-id header)
            // avoids re-sending history to every other device/tab the same user has open.
            Long userId = resolveUserId(principal, accessor);
            if (sessionId != null && userId != null) {
                SimpMessageHeaderAccessor headerAccessor = SimpMessageHeaderAccessor.create(SimpMessageType.MESSAGE);
                headerAccessor.setSessionId(sessionId);
                headerAccessor.setLeaveMutable(true);
                template.convertAndSendToUser(userId.toString(), dest, history, headerAccessor.getMessageHeaders());
            } else {
                template.convertAndSend(dest, history);
            }
        } catch (Exception ignored) {}
    }

    private List<MessageResponse> historyBroker(Long threadId, Principal principal, StompHeaderAccessor accessor) {
        Long userId = resolveUserId(principal, accessor);
        boolean accepted = threadDao.getMembership(threadId, userId)
                .map(m -> m.getStatus() == ThreadMember.Status.ACCEPTED)
                .orElse(false);
        if (!accepted) {
            throw new IllegalArgumentException("Not a member of thread " + threadId);
        }
        // Same "latest page only" contract as the REST endpoint — scrolling up for older
        // history goes through GET .../messages?before=..., not this subscribe-time push.
        return messageService.list(threadId, userId, null, 100).messages();
    }

    private Long resolveUserId(Principal principal, StompHeaderAccessor accessor) {
        if (principal != null) return Long.parseLong(principal.getName());
        Object uid = accessor.getSessionAttributes() == null ? null : accessor.getSessionAttributes().get(StompAuthChannelInterceptor.USER_ID_HEADER);
        if (uid instanceof Long) return (Long) uid;
        throw new IllegalArgumentException("Caller identity not resolvable");
    }
}
