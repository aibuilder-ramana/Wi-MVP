package com.wi.backend.chat.controller;

import com.wi.backend.media.dto.MediaDtos.AttachMediaRequest;
import com.wi.backend.media.dto.MediaDtos.MediaResponse;
import com.wi.backend.chat.dto.ChatDtos.MessagePageResponse;
import com.wi.backend.chat.dto.ChatDtos.MessageResponse;
import com.wi.backend.chat.dto.RequestDtos.SendMessageRequest;
import com.wi.backend.chat.service.MessageService;
import com.wi.backend.user.web.CurrentUser;
import com.wi.backend.user.web.UserContext;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/threads/{threadId}/messages")
public class MessageController {

    private final MessageService messageService;

    public MessageController(MessageService messageService) {
        this.messageService = messageService;
    }

    @PostMapping
    public MessageResponse send(@CurrentUser UserContext me, @PathVariable Long threadId,
                                @RequestBody @Valid SendMessageRequest request) {
        return messageService.send(threadId, me.id(), request);
    }

    @PostMapping("/{messageId}/media")
    public MediaResponse attachMedia(@PathVariable Long threadId, @PathVariable Long messageId,
                                     @RequestBody @Valid AttachMediaRequest request) {
        return messageService.attachMedia(threadId, messageId, request);
    }

    /** {@code before} (a message id) pages backward into history; {@code after} fetches only
     *  what's newer than a message id already held locally (mutually exclusive with before);
     *  omit both for the latest page. */
    @GetMapping
    public MessagePageResponse list(@CurrentUser UserContext me, @PathVariable Long threadId,
                                    @RequestParam(required = false) Long before,
                                    @RequestParam(required = false) Long after,
                                    @RequestParam(defaultValue = "100") int limit) {
        if (after != null) {
            return messageService.listAfter(threadId, me.id(), after, limit);
        }
        return messageService.list(threadId, me.id(), before, limit);
    }
}