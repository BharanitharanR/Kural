package com.kural.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import com.kural.app.live.VoiceLevels
import kotlin.math.PI
import kotlin.math.max
import kotlin.math.sin

/** Who the waveform is showing right now. */
enum class WaveSpeaker { NONE, USER, KURAL }

/**
 * A running voice waveform: green bars when the user speaks, Kural's colour when Kural speaks,
 * a slow breathing line while listening, and a flat grey line when the mic is off.
 * Reads [VoiceLevels] every frame; the newest sample enters on the right and scrolls left.
 */
@Composable
fun Waveform(listening: Boolean, modifier: Modifier = Modifier) {
    val bars = 56
    val history = remember { FloatArray(bars) }
    val owners = remember { Array(bars) { WaveSpeaker.NONE } }
    var frame by remember { mutableLongStateOf(0L) }
    val lastShift = remember { longArrayOf(0L) }

    LaunchedEffect(Unit) {
        while (true) {
            withFrameNanos { now ->
                // Scroll every ~35 ms so speech reads as a moving wave rather than a jittering bar chart.
                if (now - lastShift[0] > 35_000_000L) {
                    lastShift[0] = now
                    val user = VoiceLevels.user
                    val kural = VoiceLevels.kural
                    val who = when {
                        kural > 0.03f && kural >= user -> WaveSpeaker.KURAL
                        user > 0.06f -> WaveSpeaker.USER
                        else -> WaveSpeaker.NONE
                    }
                    for (i in 0 until bars - 1) {
                        history[i] = history[i + 1]
                        owners[i] = owners[i + 1]
                    }
                    val level = max(user, kural)
                    history[bars - 1] = history[bars - 2] * 0.35f + level * 0.65f
                    owners[bars - 1] = who
                }
                frame = now
            }
        }
    }

    Canvas(modifier) {
        val t = frame / 1_000_000_000.0
        val slot = size.width / bars
        val barWidth = slot * 0.55f
        val mid = size.height / 2
        for (i in 0 until bars) {
            val idle = if (listening) (0.04f + 0.025f * sin(t * 2.2 + i * 0.35).toFloat()) else 0.012f
            val level = max(history[i], idle)
            // Gentle taper at the edges so the wave looks centred.
            val edge = sin(PI * (i + 0.5) / bars).toFloat().coerceAtLeast(0.25f)
            val h = (level * edge * size.height * 0.95f).coerceAtLeast(4f)
            val color = when {
                !listening -> Color(0xFFB9B1A5)
                owners[i] == WaveSpeaker.KURAL -> Terracotta
                owners[i] == WaveSpeaker.USER -> Leaf
                else -> Leaf.copy(alpha = 0.45f)
            }
            drawRoundRect(
                color = color,
                topLeft = Offset(i * slot + (slot - barWidth) / 2, mid - h / 2),
                size = Size(barWidth, h),
                cornerRadius = CornerRadius(barWidth / 2, barWidth / 2),
            )
        }
    }
}
