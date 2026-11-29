package com.kural.app.live

import com.kural.app.network.KuralApi
import com.kural.app.storage.PreferencesStore

data class LiveToken(val token: String, val model: String?)

class LiveTokenException(message: String) : Exception(message)

/**
 * Where the Live session's ephemeral token comes from. Never an API key.
 * 1) A developer token pushed onto the tablet by docs/mint_live_token.sh (debug builds only), else
 * 2) the Kural backend: POST {backend}/v1/live-token.
 */
class LiveTokenSource(
    private val prefs: PreferencesStore,
    private val api: KuralApi,
    private val context: () -> com.kural.app.network.PlanRequest,
) {
    suspend fun token(): LiveToken {
        prefs.liveDevToken?.takeIf { it.isNotBlank() }?.let { return LiveToken(it, null) }
        return api.liveToken(context()) ?: throw LiveTokenException("No Live token: backend has no /v1/live-token and no dev token is set")
    }
}
