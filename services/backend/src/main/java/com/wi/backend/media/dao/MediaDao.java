package com.wi.backend.media.dao;

import com.wi.backend.media.entity.Media;
import com.wi.backend.media.repository.MediaRepository;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@Repository
public class MediaDao {

    private final MediaRepository repository;

    public MediaDao(MediaRepository repository) {
        this.repository = repository;
    }

    @Transactional
    public Media attachToUser(Long userId, Media.Kind kind, String url,
                              String contentType, Long sizeBytes) {
        return repository.save(new Media(userId, null, kind, url, contentType, sizeBytes));
    }

    @Transactional
    public Media attachToMessage(Long messageId, Media.Kind kind, String url,
                                 String contentType, Long sizeBytes) {
        return repository.save(new Media(null, messageId, kind, url, contentType, sizeBytes));
    }

    public List<Media> listForUser(Long userId) {
        return repository.findByUserIdOrderByCreatedAtAsc(userId);
    }

    public List<Media> listForMessage(Long messageId) {
        return repository.findByMessageIdOrderByCreatedAtAsc(messageId);
    }
}