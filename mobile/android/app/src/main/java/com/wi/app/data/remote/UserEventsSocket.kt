package com.wi.app.data.remote

import android.util.Log
import com.wi.app.BuildConfig
import ua.naiksoftware.stomp.Stomp
import ua.naiksoftware.stomp.StompClient
import ua.naiksoftware.stomp.dto.LifecycleEvent
import ua.naiksoftware.stomp.dto.StompHeader
import com.squareup.moshi.Moshi
import com.squareup.moshi.kotlin.reflect.KotlinJsonAdapterFactory

/**
 * A separate, long-lived connection from ChatWebSocket's per-open-thread one (which fully
 * disconnects/reconnects every time a different thread is opened) — this one connects once the
 * user is known and stays up for the app session, subscribed to this user's personal
 * "/topic/users/{id}/messages" topic. Lets the thread LIST refresh the instant a message lands in
 * ANY thread, not just whichever one is currently open, instead of waiting for the next 2s poll.
 */
class UserEventsSocket(
    private val userId: Long,
    private val onThreadMessage: (MessageDto) -> Unit,
) {
    private var client: StompClient? = null
    private val moshi = Moshi.Builder().add(KotlinJsonAdapterFactory()).build()
    private val messageAdapter = moshi.adapter(MessageDto::class.java)

    fun connect() {
        disconnect()
        val wsBase = BuildConfig.API_BASE_URL
            .replace("https://", "wss://")
            .replace("http://", "ws://")
            .trimEnd('/')
        val url = "$wsBase/ws"
        val headers = listOf(StompHeader("X-User-Id", userId.toString()))
        val stompClient = Stomp.over(Stomp.ConnectionProvider.OKHTTP, url, mapOf("X-User-Id" to userId.toString()))
        client = stompClient
        stompClient.lifecycle().subscribe { event: LifecycleEvent ->
            when (event.type) {
                LifecycleEvent.Type.OPENED -> Log.d("UserEventsWS", "opened $url")
                LifecycleEvent.Type.CLOSED -> Log.d("UserEventsWS", "closed")
                LifecycleEvent.Type.ERROR -> Log.e("UserEventsWS", "error", event.exception)
                else -> {}
            }
        }
        stompClient.topic("/topic/users/$userId/messages").subscribe { msg: ua.naiksoftware.stomp.dto.StompMessage ->
            try {
                messageAdapter.fromJson(msg.payload)?.let(onThreadMessage)
            } catch (e: Exception) {
                Log.e("UserEventsWS", "parse error", e)
            }
        }
        stompClient.connect(headers)
    }

    fun disconnect() {
        client?.disconnect()
        client = null
    }
}
