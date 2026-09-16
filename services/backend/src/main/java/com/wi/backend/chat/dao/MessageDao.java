package com.wi.backend.chat.dao;

import com.wi.backend.chat.entity.ChatThread;
import com.wi.backend.chat.entity.Message;
import com.wi.backend.user.entity.User;
import com.wi.backend.chat.repository.MessageRepository;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.util.ArrayList;
import java.util.Collections;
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

    @Transactional
    public Message save(ChatThread thread, User sender, String body, boolean encrypted) {
        return repository.save(new Message(thread, sender, body, encrypted));
    }

    public List<Message> listByThread(Long threadId) {
        return repository.findByThreadIdOrderBySentAtAsc(threadId);
    }

    /** A page of at most {@code limit} messages, oldest-first, plus whether older ones remain.
     *  {@code beforeId} null means "most recent page"; otherwise "the page just before this id". */
    public MessagePage listPage(Long threadId, Long beforeId, int limit) {
        // Ask for one extra row purely to know whether more history exists past this page,
        // without a separate count query.
        PageRequest request = PageRequest.of(0, limit + 1);
        List<Message> newestFirst = beforeId == null
                ? repository.findByThreadIdOrderByIdDesc(threadId, request)
                : repository.findByThreadIdAndIdLessThanOrderByIdDesc(threadId, beforeId, request);
        boolean hasMore = newestFirst.size() > limit;
        List<Message> page = hasMore ? newestFirst.subList(0, limit) : newestFirst;
        List<Message> oldestFirst = new ArrayList<>(page);
        Collections.reverse(oldestFirst);
        return new MessagePage(oldestFirst, hasMore);
    }

    public record MessagePage(List<Message> messages, boolean hasMore) {
    }

    /** Messages strictly newer than {@code afterId}, oldest-first — the "what's new since I last
     *  synced" cursor, as opposed to {@link #listPage} which pages backward into history. Used to
     *  catch up a thread that already has cached messages without re-pulling the whole page. */
    public MessagePage listAfter(Long threadId, Long afterId, int limit) {
        PageRequest request = PageRequest.of(0, limit + 1);
        List<Message> oldestFirst = repository.findByThreadIdAndIdGreaterThanOrderByIdAsc(threadId, afterId, request);
        boolean hasMore = oldestFirst.size() > limit;
        List<Message> page = hasMore ? oldestFirst.subList(0, limit) : oldestFirst;
        return new MessagePage(page, hasMore);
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