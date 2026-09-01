package com.wi.backend.chat.dao;

import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.Message;
import com.wi.backend.user.entity.User;
import com.wi.backend.chat.repository.MessageRepository;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Optional;

@Repository
public class MessageDao {

    private final MessageRepository repository;

    public MessageDao(MessageRepository repository) {
        this.repository = repository;
    }

    @Transactional
    public Message save(ChatThread thread, User sender, String body) {
        return repository.save(new Message(thread, sender, body));
    }

    public List<Message> listByThread(Long threadId) {
        return repository.findByThreadIdOrderBySentAtAsc(threadId);
    }

    public Optional<Message> getLastMessage(Long threadId) {
        return repository.findFirstByThreadIdOrderBySentAtDesc(threadId);
    }

    public long countForThread(Long threadId) {
        return repository.countByThreadId(threadId);
    }

    @Transactional
    public void deleteAllForThread(Long threadId) {
        repository.deleteByThreadId(threadId);
    }
}