package com.wi.backend.chat;

import com.wi.backend.chat.dto.ChatDtos.MessageResponse;
import com.wi.backend.chat.dto.ChatDtos.PresenceEvent;
import com.wi.backend.chat.dto.ChatDtos.TypingEvent;
import com.wi.backend.chat.dto.RequestDtos.TypingRequest;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.messaging.converter.MappingJackson2MessageConverter;
import org.springframework.messaging.simp.stomp.StompFrameHandler;
import org.springframework.messaging.simp.stomp.StompHeaders;
import org.springframework.messaging.simp.stomp.StompSession;
import org.springframework.messaging.simp.stomp.StompSessionHandler;
import org.springframework.messaging.simp.stomp.StompSessionHandlerAdapter;
import org.springframework.web.client.RestClientException;
import org.springframework.web.socket.client.standard.StandardWebSocketClient;
import org.springframework.web.socket.messaging.WebSocketStompClient;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;

import java.lang.reflect.Type;
import java.util.Map;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

/**
 * End-to-end tests for the STOMP WebSocket channel.
 *
 * <ul>
 *   <li>CONNECT requires a valid {@code X-User-Id} header</li>
 *   <li>new messages created over REST arrive on
 *       {@code /topic/threads/{id}/messages}</li>
 *   <li>membership changes arrive on {@code /topic/threads/{id}/presence}</li>
 *   <li>typing indicators sent to {@code /app/threads/{id}/typing} are
 *       relayed to {@code /topic/threads/{id}/typing}</li>
 * </ul>
 *
 * REST calls use {@link TestRestTemplate} against the same embedded server the
 * WebSocket connects to; ids are always derived from API responses.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class WebSocketIntegrationTest {

    @LocalServerPort
    private int port;

    @Autowired
    private TestRestTemplate rest;

    @Test
    void connectRejectsUnknownUser() {
        WebSocketStompClient client = stompClient();
        StompSessionHandler handler = new StompSessionHandlerAdapter() {
        };
        CompletableFuture<Boolean> failed = new CompletableFuture<>();
        client.connectAsync("ws://localhost:" + port + "/ws",(org.springframework.web.socket.WebSocketHttpHeaders) null,
                new StompHeaders(), handler).whenComplete((session, ex) -> {
            if (ex != null) {
                failed.complete(true);
            } else {
                session.disconnect();
                failed.complete(false);
            }
        });
        try {
            assertTrue(failed.get(10, TimeUnit.SECONDS),
                    "connection with no X-User-Id header should be rejected");
        } catch (Exception e) {
            fail("connection attempt did not complete", e);
        }
    }

    @Test
    void messageEventsAndPresenceAndTypingFlow() throws Exception {
        long aliceId = register("+910000000101", "Alice");
        long bobId = register("+910000000102", "Bob");
        long threadId = createDirectThread(aliceId, "+910000000102");

        WebSocketStompClient aliceClient = stompClient();
        StompSession alice = connect(aliceClient, aliceId);
        WebSocketStompClient bobClient = stompClient();
        StompSession bob = connect(bobClient, bobId);

        BlockingQueue<MessageResponse> messages = new LinkedBlockingQueue<>();
        BlockingQueue<PresenceEvent> presence = new LinkedBlockingQueue<>();
        BlockingQueue<TypingEvent> typing = new LinkedBlockingQueue<>();

        alice.subscribe("/topic/threads/" + threadId + "/messages",
                frameQueue(messages, MessageResponse.class));
        bob.subscribe("/topic/threads/" + threadId + "/presence",
                frameQueue(presence, PresenceEvent.class));
        bob.subscribe("/topic/threads/" + threadId + "/typing",
                frameQueue(typing, TypingEvent.class));

        // Subscribes are fire-and-forget frames: give the broker a moment to
        // register them before triggering the broadcasts below.
        Thread.sleep(500);

        // 1. Message created via REST -> realtime event on the topic.
        rest.postForEntity("/api/threads/" + threadId + "/messages",
                new HttpEntity<>(Map.of("body", "hello over ws"), headers(aliceId)),
                String.class);
        MessageResponse event = messages.poll(10, TimeUnit.SECONDS);
        if (event == null) {
            fail("no message event received");
        }
        assertEquals("hello over ws", event.body());
        assertEquals(threadId, event.threadId());

        // 2. Typing indicator -> relayed to the typing topic.
        alice.send("/app/threads/" + threadId + "/typing", new TypingRequest(true));
        TypingEvent typingEvent = typing.poll(10, TimeUnit.SECONDS);
        if (typingEvent == null) {
            fail("no typing event received");
        }
        assertEquals(aliceId, typingEvent.userId());
        assertTrue(typingEvent.typing());

        // 3. Membership change (bob leaves via REST) -> presence broadcast.
        rest.exchange("/api/threads/" + threadId + "/leave", HttpMethod.POST,
                new HttpEntity<>(headers(bobId)), String.class);
        PresenceEvent presenceEvent = presence.poll(10, TimeUnit.SECONDS);
        if (presenceEvent == null) {
            fail("no presence event received");
        }
        assertEquals(threadId, presenceEvent.threadId());
        assertEquals(bobId, presenceEvent.userId());
        assertEquals("LEFT", presenceEvent.status());

        alice.disconnect();
        bob.disconnect();
    }

    private WebSocketStompClient stompClient() {
        WebSocketStompClient client = new WebSocketStompClient(new StandardWebSocketClient());
        ObjectMapper mapper = new ObjectMapper().registerModule(new JavaTimeModule());
        client.setMessageConverter(new MappingJackson2MessageConverter(mapper));
        return client;
    }

    private StompSession connect(WebSocketStompClient client, long userId) throws Exception {
        StompHeaders connectHeaders = new StompHeaders();
        connectHeaders.set("X-User-Id", Long.toString(userId));
        return client.connectAsync("ws://localhost:" + port + "/ws",
                (org.springframework.web.socket.WebSocketHttpHeaders) null,
                connectHeaders, new StompSessionHandlerAdapter() {
                }).get(10, TimeUnit.SECONDS);
    }

    private <T> StompFrameHandler frameQueue(BlockingQueue<T> queue, Class<T> type) {
        return new StompFrameHandler() {
            @Override
            public Type getPayloadType(StompHeaders headers) {
                return type;
            }

            @Override
            public void handleFrame(StompHeaders headers, Object payload) {
                queue.add(type.cast(payload));
            }
        };
    }

    private HttpHeaders headers(long userId) {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        headers.set("X-User-Id", Long.toString(userId));
        return headers;
    }

    private long parseId(String body) {
        return Long.parseLong(body.split("\"id\":")[1].split(",")[0].trim());
    }

    private long register(String phone, String name) {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        ResponseEntity<String> response = rest.postForEntity("/api/users",
                new HttpEntity<>(Map.of("phone", phone, "displayName", name), headers),
                String.class);
        if (!response.getStatusCode().is2xxSuccessful()) {
            throw new RestClientException("register failed: " + response.getBody());
        }
        return parseId(response.getBody());
    }

    private long createDirectThread(long creatorId, String inviteePhone) {
        ResponseEntity<String> response = rest.postForEntity("/api/threads/direct",
                new HttpEntity<>(Map.of("inviteePhone", inviteePhone), headers(creatorId)),
                String.class);
        if (!response.getStatusCode().is2xxSuccessful()) {
            throw new RestClientException("thread create failed: " + response.getBody());
        }
        return parseId(response.getBody());
    }
}