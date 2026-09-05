package com.wi.backend.chat.repository;
import com.wi.backend.chat.entity.VibePost;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.transaction.annotation.Transactional;

public interface VibePostRepository extends JpaRepository<VibePost, Long> {

    /** Unlink (not delete) — the vibe's own history/recommendations survive its group being deleted. */
    @Modifying
    @Transactional
    @Query("UPDATE VibePost v SET v.thread = NULL WHERE v.thread.id = :threadId")
    void unlinkThread(Long threadId);
}