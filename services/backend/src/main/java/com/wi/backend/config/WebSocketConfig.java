package com.wi.backend.config;

import com.wi.backend.user.web.StompAuthChannelInterceptor;
import org.springframework.context.annotation.Configuration;
import org.springframework.messaging.simp.config.ChannelRegistration;
import org.springframework.messaging.simp.config.MessageBrokerRegistry;
import org.springframework.web.socket.config.annotation.EnableWebSocketMessageBroker;
import org.springframework.web.socket.config.annotation.StompEndpointRegistry;
import org.springframework.web.socket.config.annotation.WebSocketMessageBrokerConfigurer;

/**
 * STOMP-over-WebSocket configuration.
 *
 * <ul>
 *   <li>Endpoints: raw WebSocket at {@code /ws} (no SockJS — the client is a
 *       native Android app, not a browser)</li>
 *   <li>Broker: in-memory simple broker, pre-fixed topics under
 *       {@code /topic/threads/{threadId}/...}</li>
 *   <li>Inbound: client-to-server destinations under {@code /app}</li>
 *   <li>Auth: the {@code X-User-Id} header is validated on every CONNECT by
 *       {@link StompAuthChannelInterceptor}</li>
 * </ul>
 */
@Configuration
@EnableWebSocketMessageBroker
public class WebSocketConfig implements WebSocketMessageBrokerConfigurer {

    private final StompAuthChannelInterceptor stompAuthInterceptor;

    public WebSocketConfig(StompAuthChannelInterceptor stompAuthInterceptor) {
        this.stompAuthInterceptor = stompAuthInterceptor;
    }

    @Override
    public void registerStompEndpoints(StompEndpointRegistry registry) {
        registry.addEndpoint("/ws");
    }

    @Override
    public void configureMessageBroker(MessageBrokerRegistry registry) {
        registry.enableSimpleBroker("/topic");
        registry.setApplicationDestinationPrefixes("/app");
    }

    @Override
    public void configureClientInboundChannel(ChannelRegistration registration) {
        registration.interceptors(stompAuthInterceptor);
    }
}