package com.wi.backend.chat.websocket;

import com.wi.backend.chat.dto.ChatDtos.MessageResponse;
import com.wi.backend.chat.dto.ChatDtos.PresenceEvent;
import com.wi.backend.chat.dto.ChatDtos.TypingEvent;
import org.springframework.messaging.simp.SimpMessagingTemplate;
import org.springframework.stereotype.Component;

/**
 * Broadcasts realtime events for a thread over STOMP:
 * <ul>
 *   <li>{@code /topic/threads/{threadId}/messages} — new messages, sent by
 *       {@code MessageService} after a REST create</li>
 *   <li>{@code /topic/threads/{threadId}/presence} — member state changes
 *       (join / remove / leave) from {@code MembershipService}</li>
 *   <li>{@code /topic/threads/{threadId}/typing} — typing indicators relayed
 *       from the {@code /app/threads/{threadId}/typing} inbound destination</li>
 * </ul>
 *
 * <p>Creation, listing and history stay REST; this channel is events only.
 */
@Component
public class ThreadEventsPublisher {

    private final SimpMessagingTemplate template;

    public ThreadEventsPublisher(SimpMessagingTemplate template) {
        this.template = template;
    }

    private String messageTopic(Long threadId) {
        return "/topic/threads/" + threadId + "/messages";
    }

    public void messageCreated(MessageResponse message) {
        template.convertAndSend(messageTopic(message.threadId()), message);
    }

    /**
     * Same message, additionally broadcast to one accepted member's personal topic — lets that
     * member's thread LIST update the instant it arrives (new preview, reordered), even while
     * they're just browsing the list and have no per-thread subscription open. Call once per
     * accepted member of the thread.
     */
    public void threadListUpdated(Long userId, MessageResponse message) {
        template.convertAndSend("/topic/users/" + userId + "/messages", message);
    }

    public void presenceChanged(Long threadId, Long userId, String status) {
        template.convertAndSend("/topic/threads/" + threadId + "/presence",
                new PresenceEvent(threadId, userId, status));
    }

    public void typing(Long threadId, Long userId, boolean typing) {
        template.convertAndSend("/topic/threads/" + threadId + "/typing",
                new TypingEvent(threadId, userId, typing));
    }
}