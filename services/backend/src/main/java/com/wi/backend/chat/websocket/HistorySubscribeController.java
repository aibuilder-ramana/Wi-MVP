package com.wi.backend.chat.websocket;

import com.wi.backend.chat.dto.ChatDtos.MessageResponse;
import com.wi.backend.chat.service.MessageService;
import com.wi.backend.chat.dao.ThreadDao;
import com.wi.backend.chat.entity.ThreadMember;
import com.wi.backend.user.web.StompAuthChannelInterceptor;
import org.springframework.messaging.handler.annotation.DestinationVariable;
import org.springframework.messaging.simp.annotation.SubscribeMapping;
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

    // Also support explicit history via REST-like STOMP app destination
    @SubscribeMapping("/threads/{threadId}/messages")
    public List<MessageResponse> historyApp(@DestinationVariable Long threadId,
                                         Principal principal,
                                         StompHeaderAccessor accessor) {
        return historyBroker(threadId, principal, accessor);
    }

    // For broker /topic subscriptions, listen for SessionSubscribeEvent and push history
    @org.springframework.context.event.EventListener
    public void onSubscribe(org.springframework.web.socket.messaging.SessionSubscribeEvent event) {
        StompHeaderAccessor accessor = StompHeaderAccessor.wrap(event.getMessage());
        String dest = accessor.getDestination();
        if (dest == null || !dest.matches("/topic/threads/\\d+/messages")) return;
        try {
            Long threadId = Long.parseLong(dest.replaceAll(".*/(\\d+)/.*", "$1"));
            Principal principal = event.getUser();
            List<MessageResponse> history = historyBroker(threadId, principal, accessor);
            // Send history only to the subscribing session
            String sessionId = accessor.getSessionId();
            if (sessionId != null) {
                template.convertAndSendToUser(sessionId, dest, history);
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
        return messageService.list(threadId, userId);
    }

    private Long resolveUserId(Principal principal, StompHeaderAccessor accessor) {
        if (principal != null) return Long.parseLong(principal.getName());
        Object uid = accessor.getSessionAttributes() == null ? null : accessor.getSessionAttributes().get(StompAuthChannelInterceptor.USER_ID_HEADER);
        if (uid instanceof Long) return (Long) uid;
        throw new IllegalArgumentException("Caller identity not resolvable");
    }
}
