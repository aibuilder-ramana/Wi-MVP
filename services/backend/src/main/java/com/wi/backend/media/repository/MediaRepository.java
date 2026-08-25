package com.wi.backend.media.repository;

import com.wi.backend.media.entity.Media;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface MediaRepository extends JpaRepository<Media, Long> {

    List<Media> findByUserIdOrderByCreatedAtAsc(Long userId);

    List<Media> findByMessageIdOrderByCreatedAtAsc(Long messageId);
}