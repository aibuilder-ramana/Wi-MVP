package com.wi.backend.user.controller;

import com.wi.backend.media.dto.MediaDtos.AttachMediaRequest;
import com.wi.backend.media.dto.MediaDtos.MediaResponse;
import com.wi.backend.user.dto.UserDtos.RegisterUserRequest;
import com.wi.backend.user.dto.UserDtos.UpdatePublicKeyRequest;
import com.wi.backend.user.dto.UserDtos.UserResponse;
import com.wi.backend.user.service.UserService;
import com.wi.backend.user.web.CurrentUser;
import com.wi.backend.user.web.UserContext;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;

import java.util.List;

@RestController
@RequestMapping("/api/users")
public class UserController {

    private final UserService userService;

    public UserController(UserService userService) {
        this.userService = userService;
    }

    @PostMapping
    public UserResponse register(@RequestBody @Valid RegisterUserRequest request) {
        return userService.register(request);
    }

    /** Look up a user by phone — used to check "is this contact already on Wi" before inviting them. */
    @GetMapping("/by-phone/{phone}")
    public UserResponse byPhone(@PathVariable String phone) {
        return userService.getByPhone(phone);
    }

    /** All registered Wi users (with last-seen), for the "New chat" contact picker. */
    @GetMapping
    public List<UserResponse> list() {
        return userService.listAll();
    }

    /** Attach a profile photo (or other media) to the current user. */
    @PostMapping("/me/media")
    public MediaResponse attachMedia(@CurrentUser UserContext me,
                                     @RequestBody @Valid AttachMediaRequest request) {
        return userService.attachMedia(me.id(), request);
    }

    /** Registers/updates this user's E2E public keyset — the server stores and hands this back
     *  out via {@link #list()}/{@link #byPhone} so other clients can encrypt to it. The matching
     *  private key never leaves the caller's device. */
    @PutMapping("/{userId}/public-key")
    public UserResponse updatePublicKey(@PathVariable Long userId, @RequestBody @Valid UpdatePublicKeyRequest request) {
        return userService.updatePublicKey(userId, request.publicKey());
    }
}