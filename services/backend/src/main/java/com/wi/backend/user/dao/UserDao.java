package com.wi.backend.user.dao;

import com.wi.backend.user.entity.User;
import com.wi.backend.user.repository.UserRepository;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

@Repository
public class UserDao {

    private final UserRepository repository;

    public UserDao(UserRepository repository) {
        this.repository = repository;
    }

    @Transactional
    public User findByPhoneOrCreate(String phone, String displayName) {
        return repository.findByPhone(phone)
                .orElseGet(() -> repository.save(new User(phone, displayName)));
    }

    public User getById(Long id) {
        return repository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("User not found: " + id));
    }

    public boolean existsByPhone(String phone) {
        return repository.findByPhone(phone).isPresent();
    }

    public User getByPhone(String phone) {
        return repository.findByPhone(phone)
                .orElseThrow(() -> new IllegalArgumentException("User not on Wi: " + phone));
    }

    public java.util.List<User> listAll() {
        return repository.findAll();
    }

    /** Called from every authenticated entry point (REST header, STOMP CONNECT) to drive "last seen". */
    @Transactional
    public void touchLastActive(Long id) {
        repository.findById(id).ifPresent(u -> {
            u.setLastActiveAt(java.time.Instant.now());
            repository.save(u);
        });
    }
}