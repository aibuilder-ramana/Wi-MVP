package com.wi.backend.chat.websocket;

import com.wi.backend.chat.dao.ThreadDao;
import com.wi.backend.chat.dto.RequestDtos.TypingRequest;
import com.wi.backend.chat.entity.ThreadMember;
import com.wi.backend.user.web.StompAuthChannelInterceptor;
import org.springframework.messaging.handler.annotation.DestinationVariable;
import org.springframework.messaging.handler.annotation.MessageMapping;
import org.springframework.messaging.handler.annotation.Payload;
import org.springframework.messaging.simp.stomp.StompHeaderAccessor;
import org.springframework.stereotype.Controller;

import java.security.Principal;

/**
 * Inbound STOMP destination for typing indicators. The caller identity comes
 * from the {@code X-User-Id} header attached at CONNECT time (see
 * {@link StompAuthChannelInterceptor}); only accepted members may publish.
 */
@Controller
public class TypingController {

    private final ThreadDao threadDao;
    private final ThreadEventsPublisher publisher;

    public TypingController(ThreadDao threadDao, ThreadEventsPublisher publisher) {
        this.threadDao = threadDao;
        this.publisher = publisher;
    }

    @MessageMapping("/threads/{threadId}/typing")
    public void typing(@DestinationVariable Long threadId,
                       @Payload TypingRequest request,
                       Principal principal,
                       StompHeaderAccessor accessor) {
        Long userId = resolveUserId(principal, accessor);
        requireAcceptedMember(threadId, userId);
        publisher.typing(threadId, userId, request.typing());
    }

    private Long resolveUserId(Principal principal, StompHeaderAccessor accessor) {
        if (principal != null) {
            return Long.parseLong(principal.getName());
        }
        Object userId = accessor.getSessionAttributes() == null
                ? null
                : accessor.getSessionAttributes().get(StompAuthChannelInterceptor.USER_ID_HEADER);
        if (userId instanceof Long) {
            return (Long) userId;
        }
        throw new IllegalArgumentException("Caller identity not resolvable");
    }

    private void requireAcceptedMember(Long threadId, Long userId) {
        boolean accepted = threadDao.getMembership(threadId, userId)
                .map(member -> member.getStatus() == ThreadMember.Status.ACCEPTED)
                .orElse(false);
        if (!accepted) {
            throw new IllegalArgumentException(
                    "Only accepted members can publish typing for thread " + threadId);
        }
    }
}