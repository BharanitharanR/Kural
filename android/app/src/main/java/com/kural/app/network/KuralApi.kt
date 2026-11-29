package com.kural.app.network

import com.kural.app.planner.PlannerException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit

/** HTTP client for the Kural planner server. The base URL comes from Settings at call time. */
class KuralApi(
    private val baseUrl: () -> String,
    private val client: OkHttpClient = defaultClient(),
) {
    data class PlanCall(val requestJson: String, val responseJson: String)

    suspend fun health(): Boolean = withContext(Dispatchers.IO) {
        try {
            val request = Request.Builder().url(url("/health")).get().build()
            client.newCall(request).execute().use { it.isSuccessful }
        } catch (e: IOException) {
            false
        } catch (e: IllegalArgumentException) {
            false
        }
    }

    suspend fun plan(request: PlanRequest): PlanCall = withContext(Dispatchers.IO) {
        val json = request.toJson()
        val httpRequest = try {
            Request.Builder()
                .url(url("/v1/plan"))
                .post(json.toRequestBody(JSON))
                .build()
        } catch (e: IllegalArgumentException) {
            throw PlannerException("Backend URL is not valid: ${baseUrl()}", e)
        }
        try {
            client.newCall(httpRequest).execute().use { response ->
                val body = response.body?.string().orEmpty()
                if (!response.isSuccessful) {
                    throw PlannerException("Planner server returned HTTP ${response.code}")
                }
                PlanCall(json, body)
            }
        } catch (e: IOException) {
            throw PlannerException("Cannot reach planner server at ${baseUrl()}", e)
        }
    }

    /** POST /v1/live-token on the Kural backend. Null when the backend doesn't offer it or is unreachable. */
    suspend fun liveToken(context: PlanRequest? = null): com.kural.app.live.LiveToken? = withContext(Dispatchers.IO) {
        try {
            // Same names-only context as /v1/plan, so the backend can lock the Live prompt server-side.
            val body = context?.toJson() ?: "{}"
            val request = Request.Builder().url(url("/v1/live-token")).post(body.toRequestBody(JSON)).build()
            client.newCall(request).execute().use { response ->
                if (!response.isSuccessful) return@use null
                val json = org.json.JSONObject(response.body?.string().orEmpty())
                val token = json.optString("token").takeIf { it.isNotBlank() } ?: return@use null
                com.kural.app.live.LiveToken(token, json.optString("model").takeIf { it.isNotBlank() })
            }
        } catch (e: Exception) {
            null
        }
    }

    /** Backend missions (find help, place calls, WhatsApp via Adiyan). */
    val missions: MissionService = object : MissionService {
        override suspend fun startHelp(request: HelpRequest) = missionCall("/v1/missions/help", request.toJson())
        override suspend fun callPerson(request: CallPersonRequest) = missionCall("/v1/missions/call-person", request.toJson())
        override suspend fun status(missionId: String) =
            missionCall("/v1/missions/" + java.net.URLEncoder.encode(missionId, "UTF-8"), body = null)
        override suspend fun choose(missionId: String, choice: String) = missionCall(
            "/v1/missions/" + java.net.URLEncoder.encode(missionId, "UTF-8") + "/choice",
            org.json.JSONObject().put("choice", choice).toString(),
        )
    }

    private suspend fun missionCall(path: String, body: String?): MissionStatus = withContext(Dispatchers.IO) {
        val request = try {
            Request.Builder().url(url(path)).apply {
                if (body == null) get() else post(body.toRequestBody(JSON))
            }.build()
        } catch (e: IllegalArgumentException) {
            throw MissionException("Backend URL is not valid", e)
        }
        try {
            client.newCall(request).execute().use { response ->
                val text = response.body?.string().orEmpty()
                if (!response.isSuccessful) throw MissionException("HTTP ${response.code}")
                try {
                    MissionStatus.parse(text)
                } catch (e: Exception) {
                    throw MissionException("bad mission response", e)
                }
            }
        } catch (e: IOException) {
            throw MissionException("cannot reach backend", e)
        }
    }

    private fun url(path: String) = baseUrl().trimEnd('/') + path

    companion object {
        private val JSON = "application/json; charset=utf-8".toMediaType()

        fun defaultClient(): OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(5, TimeUnit.SECONDS)
            .readTimeout(45, TimeUnit.SECONDS)
            .callTimeout(60, TimeUnit.SECONDS)
            .build()
    }
}
