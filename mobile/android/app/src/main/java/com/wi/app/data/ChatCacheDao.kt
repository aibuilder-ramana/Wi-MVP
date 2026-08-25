package com.wi.app.data

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import kotlinx.coroutines.flow.Flow

@Dao
interface ChatThreadCacheDao {
    // Fixed order by id — deliberately NOT by last-message time. A thread's position in the
    // list must not change just because a new message arrived (disabled for now, per feedback).
    @Query("SELECT * FROM chat_thread_cache ORDER BY id DESC")
    fun observeAll(): Flow<List<ChatThreadCacheEntity>>

    @Query("SELECT * FROM chat_thread_cache WHERE id = :id")
    suspend fun getById(id: Long): ChatThreadCacheEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(thread: ChatThreadCacheEntity)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(threads: List<ChatThreadCacheEntity>)

    @Query("DELETE FROM chat_thread_cache WHERE id = :id")
    suspend fun deleteById(id: Long)
}

@Dao
interface ChatMessageCacheDao {
    @Query("SELECT * FROM chat_message_cache WHERE threadId = :threadId ORDER BY sentAt ASC")
    suspend fun getForThread(threadId: Long): List<ChatMessageCacheEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(message: ChatMessageCacheEntity): Long

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertAll(messages: List<ChatMessageCacheEntity>)

    @Query("DELETE FROM chat_message_cache WHERE id = :id")
    suspend fun deleteById(id: Long)

    @Query("DELETE FROM chat_message_cache WHERE threadId = :threadId")
    suspend fun clearForThread(threadId: Long)
}

@Dao
interface ChatMemberCacheDao {
    @Query("SELECT * FROM chat_member_cache WHERE threadId = :threadId")
    suspend fun getForThread(threadId: Long): List<ChatMemberCacheEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(members: List<ChatMemberCacheEntity>)

    @Query("DELETE FROM chat_member_cache WHERE threadId = :threadId")
    suspend fun clearForThread(threadId: Long)
}
