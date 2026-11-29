package com.kural.app.missions

import com.kural.app.network.MissionOption
import com.kural.app.network.MissionService
import com.kural.app.network.MissionStatus
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** What the home screen shows while the backend works on a mission. */
data class MissionView(
    val missionId: String,
    val title: String,
    val status: String,
    val steps: List<String>,
    val summary: String?,
    val finished: Boolean,
    /** The shortlist while the backend waits for the user's pick; empty otherwise. */
    val options: List<MissionOption> = emptyList(),
) {
    val choosing: Boolean get() = options.isNotEmpty() && !finished
}

/**
 * Follows one backend mission at a time: polls GET /v1/missions/{id} until it is done or failed,
 * and hands each new spoken update to [speak] once. While the backend is "choosing", [choose] sends the user's pick.
 * Starting a new mission replaces the old one.
 */
class MissionTracker(
    private val scope: CoroutineScope,
    private val service: () -> MissionService,
    private val onChange: (MissionView?) -> Unit,
    /** [isChoice] is true when the update asks the user to pick from the shortlist. */
    private val speak: (text: String, isChoice: Boolean) -> Unit,
    private val pollMs: Long = 3_000,
    private val maxMs: Long = 20 * 60_000,
    /** Consecutive poll failures before Kural gives up following the mission. */
    private val maxFailures: Int = 5,
) {
    private var job: Job? = null
    private var title: String = ""
    private var lastSpoken: String? = null
    var current: MissionView? = null
        private set

    val awaitingChoice: Boolean get() = current?.choosing == true

    fun track(first: MissionStatus, title: String) {
        job?.cancel()
        this.title = title
        lastSpoken = null
        apply(first)
        if (first.finished) return
        job = scope.launch {
            var waited = 0L
            var failures = 0
            while (waited < maxMs) {
                delay(pollMs)
                waited += pollMs
                val id = current?.missionId ?: return@launch
                val next = try {
                    service().status(id).also { failures = 0 }
                } catch (e: Exception) {
                    if (++failures >= maxFailures) {
                        speak("Server-ல இருந்து update கிடைக்கல. கொஞ்ச நேரம் கழிச்சு கேளுங்க.", false)
                        return@launch
                    }
                    continue
                }
                apply(next)
                if (next.finished) return@launch
            }
        }
    }

    /**
     * Sends the user's pick ("1".."3", "auto", or a name as they said it). Returns false if nothing is being chosen
     * or the backend didn't accept it, so the caller can ask again.
     */
    suspend fun choose(choice: String): Boolean {
        val view = current?.takeIf { it.choosing } ?: return false
        val next = try {
            service().choose(view.missionId, choice)
        } catch (e: Exception) {
            return false
        }
        apply(next)
        return true
    }

    /** Hide the card. The backend mission itself keeps running; this only stops following it. */
    fun dismiss() {
        job?.cancel()
        job = null
        current = null
        onChange(null)
    }

    private fun apply(s: MissionStatus) {
        current = MissionView(
            missionId = s.missionId, title = title, status = s.status,
            steps = s.steps.map { it.text }.takeLast(5), summary = s.resultSummary, finished = s.finished,
            options = if (s.choosing) s.options else emptyList(),
        )
        onChange(current)
        val say = s.spokenUpdate ?: s.resultSummary?.takeIf { s.finished }
        if (say != null && say != lastSpoken) {
            lastSpoken = say
            speak(say, s.choosing)
        }
    }
}
