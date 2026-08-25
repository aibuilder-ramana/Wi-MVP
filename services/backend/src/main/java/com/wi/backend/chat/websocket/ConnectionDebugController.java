package com.wi.backend.chat.websocket;

import org.springframework.messaging.simp.user.SimpUserRegistry;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/** Dev/test-only: which user ids currently have a live STOMP/WebSocket session. */
@RestController
public class ConnectionDebugController {

    private final SimpUserRegistry userRegistry;

    public ConnectionDebugController(SimpUserRegistry userRegistry) {
        this.userRegistry = userRegistry;
    }

    public record ConnectedUsersResponse(List<Long> connectedUserIds) {
    }

    @GetMapping("/api/debug/ws-connections")
    public ConnectedUsersResponse connectedUsers() {
        List<Long> ids = userRegistry.getUsers().stream()
                .map(u -> Long.parseLong(u.getName()))
                .toList();
        return new ConnectedUsersResponse(ids);
    }

    @GetMapping("/api/debug/ws-connections/{userId}")
    public boolean isConnected(@PathVariable Long userId) {
        return userRegistry.getUser(userId.toString()) != null;
    }
}
