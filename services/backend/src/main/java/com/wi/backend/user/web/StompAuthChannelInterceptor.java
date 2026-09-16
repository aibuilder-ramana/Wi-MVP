package com.wi.backend.user.web;

import com.wi.backend.user.dao.UserDao;
import com.wi.backend.user.entity.User;
import org.springframework.messaging.Message;
import org.springframework.messaging.MessageChannel;
import org.springframework.messaging.MessageDeliveryException;
import org.springframework.messaging.simp.SimpMessageHeaderAccessor;
import org.springframework.messaging.simp.stomp.StompCommand;
import org.springframework.messaging.simp.stomp.StompHeaderAccessor;
import org.springframework.messaging.support.ChannelInterceptor;
import org.springframework.stereotype.Component;

import java.security.Principal;
import java.util.Map;

/**
 * WebSocket analog of {@link UserContextArgumentResolver}: validates the
 * {@code X-User-Id} STOMP CONNECT header and builds the session {@link Principal}
 * that the rest of the STOMP messaging stack sees.
 */
@Component
public class StompAuthChannelInterceptor implements ChannelInterceptor {

    public static final String USER_ID_HEADER = "X-User-Id";

    private final UserDao userDao;

    public StompAuthChannelInterceptor(UserDao userDao) {
        this.userDao = userDao;
    }

    @Override
    public Message<?> preSend(Message<?> message, MessageChannel channel) {
        StompHeaderAccessor accessor = StompHeaderAccessor.wrap(message);
        if (accessor.getCommand() == StompCommand.CONNECT || accessor.getCommand() == StompCommand.STOMP) {
            return authenticate(message, accessor);
        }
        Map<String, Object> sessionAttributes = accessor.getSessionAttributes();
        Object userId = sessionAttributes == null ? null : sessionAttributes.get(USER_ID_HEADER);
        if (userId instanceof Long && accessor.getUser() == null) {
            accessor.setUser(new SimpleStompUser((Long) userId));
        }
        return message;
    }

    private Message<?> authenticate(Message<?> message, StompHeaderAccessor accessor) {
        String header = accessor.getFirstNativeHeader(USER_ID_HEADER);
        if (header == null || header.isBlank()) {
            throw new MessageDeliveryException("Missing " + USER_ID_HEADER + " STOMP header");
        }
        final Long userId;
        try {
            userId = Long.parseLong(header.trim());
        } catch (NumberFormatException e) {
            throw new MessageDeliveryException("Invalid " + USER_ID_HEADER + " STOMP header: " + header);
        }
        User user;
        try {
            user = userDao.getById(userId);
        } catch (RuntimeException e) {
            // Includes the DataAccessException wrapper Spring's @Repository
            // proxy throws around IllegalArgumentException from getById.
            throw new MessageDeliveryException(e.getMessage());
        }
        accessor.setUser(new SimpleStompUser(user.getId()));
        userDao.touchLastActive(user.getId());
        Map<String, Object> sessionAttributes = accessor.getSessionAttributes();
        if (sessionAttributes != null) {
            sessionAttributes.put(USER_ID_HEADER, user.getId());
        }
        return message;
    }

    private record SimpleStompUser(Long id) implements Principal {
        @Override
        public String getName() {
            return id.toString();
        }
    }
}