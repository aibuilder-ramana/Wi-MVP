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
 * Single-server WebSocket for 2-3 person chatting.
 * When offline user comes back, first setup STOMP connect to wss://.../ws with X-User-Id,
 * then SUBSCRIBE to /topic/threads/{id}/messages — backend HistorySubscribeController
 * immediately sends all older messages (history), then live messages via broadcast.
 * Like WhatsApp single server: history first, then new.
 */
class ChatWebSocket(
    private val userId: Long,
    private val onHistory: (List<MessageDto>) -> Unit,
    private val onNewMessage: (MessageDto) -> Unit,
) {
    private var client: StompClient? = null
    private val moshi = Moshi.Builder().add(KotlinJsonAdapterFactory()).build()
    private val historyAdapter = moshi.adapter(Array<MessageDto>::class.java)
    private val messageAdapter = moshi.adapter(MessageDto::class.java)

    fun connect(threadId: Long) {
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
                LifecycleEvent.Type.OPENED -> Log.d("ChatWS", "opened $url")
                LifecycleEvent.Type.CLOSED -> Log.d("ChatWS", "closed")
                LifecycleEvent.Type.ERROR -> Log.e("ChatWS", "error", event.exception)
                else -> {}
            }
        }
        stompClient.topic("/topic/threads/$threadId/messages").subscribe { msg: ua.naiksoftware.stomp.dto.StompMessage ->
            try {
                val payload = msg.payload
                if (payload.trim().startsWith("[")) {
                    val type = com.squareup.moshi.Types.newParameterizedType(List::class.java, MessageDto::class.java)
                    val adapter = moshi.adapter<List<MessageDto>>(type)
                    val list = adapter.fromJson(payload) ?: emptyList()
                    if (list.isNotEmpty()) onHistory(list)
                } else {
                    val single = messageAdapter.fromJson(payload)
                    if (single != null) onNewMessage(single)
                }
            } catch (e: Exception) {
                Log.e("ChatWS", "parse error", e)
            }
        }
        stompClient.connect(headers)
    }

    fun disconnect() {
        client?.disconnect()
        client = null
    }

    fun sendTyping(threadId: Long, typing: Boolean) {
        val payload = "{\"typing\":$typing}"
        try {
            client?.send("/app/threads/$threadId/typing", payload)?.subscribe({},{})
        } catch (_: Exception) {}
    }
}
