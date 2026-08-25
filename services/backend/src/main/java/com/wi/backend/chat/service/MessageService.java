package com.wi.backend.chat.service;

import com.wi.backend.media.dao.MediaDao;
import com.wi.backend.media.dto.MediaDtos.AttachMediaRequest;
import com.wi.backend.media.dto.MediaDtos.MediaResponse;
import com.wi.backend.media.entity.Media;
import com.wi.backend.chat.dao.MessageDao;
import com.wi.backend.chat.dao.ThreadDao;
import com.wi.backend.user.dao.UserDao;
import com.wi.backend.chat.dto.ChatDtos.MessageResponse;
import com.wi.backend.chat.dto.RequestDtos.SendMessageRequest;
import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.Message;
import com.wi.backend.chat.entity.ThreadMember;
import com.wi.backend.user.entity.User;
import com.wi.backend.chat.websocket.ThreadEventsPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@Service
public class MessageService {

    private final UserDao userDao;
    private final ThreadDao threadDao;
    private final MessageDao messageDao;
    private final MediaDao mediaDao;
    private final ThreadEventsPublisher events;

    public MessageService(UserDao userDao, ThreadDao threadDao, MessageDao messageDao,
                          MediaDao mediaDao, ThreadEventsPublisher events) {
        this.userDao = userDao;
        this.threadDao = threadDao;
        this.messageDao = messageDao;
        this.mediaDao = mediaDao;
        this.events = events;
    }

    @Transactional
    public MessageResponse send(Long threadId, Long senderId, SendMessageRequest request) {
        ChatThread thread = threadDao.getById(threadId);
        User sender = userDao.getById(senderId);
        requireAcceptedMember(threadId, sender.getId());
        Message message = messageDao.save(thread, sender, request.body());
        MessageResponse response = toResponse(message);
        events.messageCreated(response);
        return response;
    }

    /** Attach one or more media items to an existing message. */
    @Transactional
    public MediaResponse attachMedia(Long threadId, Long messageId, AttachMediaRequest request) {
        Message message = messageDao.listByThread(threadId).stream()
                .filter(m -> m.getId().equals(messageId))
                .findFirst()
                .orElseThrow(() -> new IllegalArgumentException("Message not found: " + messageId));
        Media media = mediaDao.attachToMessage(message.getId(), Media.Kind.valueOf(request.kind()),
                request.url(), request.contentType(), request.sizeBytes());
        return toMediaResponse(media);
    }

    public List<MessageResponse> list(Long threadId, Long requesterId) {
        threadDao.getById(threadId); // 404-safe: unknown thread is a bad request
        requireAcceptedMember(threadId, requesterId);
        return messageDao.listByThread(threadId).stream().map(this::toResponse).toList();
    }

    // Backward compat for internal calls without membership check (tests)
    public List<MessageResponse> list(Long threadId) {
        threadDao.getById(threadId);
        return messageDao.listByThread(threadId).stream().map(this::toResponse).toList();
    }

    private void requireAcceptedMember(Long threadId, Long userId) {
        boolean accepted = threadDao.getMembership(threadId, userId)
                .map(m -> m.getStatus() == ThreadMember.Status.ACCEPTED)
                .orElse(false);
        if (!accepted) {
            throw new IllegalArgumentException(
                    "Only accepted members can message in thread " + threadId);
        }
    }

    private MessageResponse toResponse(Message message) {
        List<MediaResponse> media = mediaDao.listForMessage(message.getId()).stream()
                .map(this::toMediaResponse)
                .toList();
        return new MessageResponse(message.getId(), message.getThread().getId(),
                message.getSender().getId(), message.getBody(), message.getSentAt(), media);
    }

    private MediaResponse toMediaResponse(Media media) {
        return new MediaResponse(media.getId(), media.getKind().name(), media.getUrl(),
                media.getContentType(), media.getSizeBytes(), media.getCreatedAt());
    }
}