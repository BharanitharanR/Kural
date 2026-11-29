package com.kural.app.live

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.util.concurrent.TimeUnit

/** One WebSocket to the Gemini Live API, authenticated with an ephemeral token (never an API key). */
class GeminiLiveSession(
    private val token: String,
    private val onEvents: (List<LiveEvent>) -> Unit,
    private val onClosed: (reason: String, error: Boolean) -> Unit,
    private val client: OkHttpClient = OkHttpClient.Builder()
        .pingInterval(20, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build(),
) {
    private var socket: WebSocket? = null

    fun connect(setupJson: String) {
        val request = Request.Builder()
            .url(LiveProtocol.url())
            .header("Authorization", "Token $token")
            .build()
        socket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                webSocket.send(setupJson)
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                runCatching { LiveProtocol.parse(text) }.onSuccess(onEvents)
            }

            override fun onMessage(webSocket: WebSocket, bytes: okio.ByteString) {
                runCatching { LiveProtocol.parse(bytes.utf8()) }.onSuccess(onEvents)
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
                onClosed("closed $code ${reason.take(120)}", code != 1000)
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                onClosed("failed ${response?.code ?: ""} ${t.javaClass.simpleName}", true)
            }
        })
    }

    fun send(json: String): Boolean = socket?.send(json) ?: false

    fun close() {
        socket?.close(1000, "bye")
        socket = null
    }
}
