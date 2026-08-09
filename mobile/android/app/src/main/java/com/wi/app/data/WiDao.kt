package com.wi.app.data

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.Query
import androidx.room.Update
import kotlinx.coroutines.flow.Flow

@Dao
interface UserProfileDao {
    @Query("SELECT * FROM user_profile WHERE id = 1")
    fun observe(): Flow<UserProfileEntity?>

    @Query("SELECT * FROM user_profile WHERE id = 1")
    suspend fun get(): UserProfileEntity?

    @Insert
    suspend fun insert(profile: UserProfileEntity)

    @Update
    suspend fun update(profile: UserProfileEntity)
}

@Dao
interface ChatMessageDao {
    @Query("SELECT * FROM chat_message ORDER BY createdAt ASC")
    fun observeAll(): Flow<List<ChatMessageEntity>>

    @Insert
    suspend fun insert(message: ChatMessageEntity): Long
}

@Dao
interface CustomBriefDao {
    @Query("SELECT * FROM custom_brief ORDER BY createdAt ASC")
    fun observeAll(): Flow<List<CustomBriefEntity>>

    @Insert
    suspend fun insert(brief: CustomBriefEntity): Long
}
