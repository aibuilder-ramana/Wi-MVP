package com.wi.app.data

import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

@Entity(tableName = "chat_thread_cache")
data class ChatThreadCacheEntity(
    @PrimaryKey val id: Long,
    val kind: String,
    val title: String?,
    val createdBy: Long,
    val acceptedMembers: Long,
    val otherMemberName: String? = null,
    /** Other accepted members' display names, comma-joined — backs the thread list's avatar stack. */
    val memberNames: String = "",
    val messageCount: Long = 0,
    val lastMessageBody: String? = null,
    val lastMessageSenderName: String? = null,
    /** Real last-activity time (server lastMessageAt, or a stable per-id fallback for empty
     *  threads) — NOT "now", so the list order stays stable across refreshes instead of
     *  reshuffling every poll. */
    val updatedAt: Long = System.currentTimeMillis(),
    // For optimistic direct chats: store invitee name/phone locally so UI shows instantly
    val inviteeName: String? = null,
    val inviteePhone: String? = null,
)

// getForThread()/clearForThread() both filter by threadId on every thread open and every
// message send/receive — with no index, that's a full table scan once history grows past a
// handful of threads.
@Entity(tableName = "chat_message_cache", indices = [Index("threadId")])
data class ChatMessageCacheEntity(
    @PrimaryKey val id: Long,
    val threadId: Long,
    val senderId: Long,
    val body: String,
    val sentAt: Long,
    val pending: Boolean = false,
)
