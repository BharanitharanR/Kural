package com.kural.app.live

import android.annotation.SuppressLint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** Streams 16 kHz mono PCM16 from the microphone in ~100 ms chunks on its own thread. */
class MicStreamer(private val onChunk: (ByteArray, Int) -> Unit) {
    @Volatile private var running = false
    private var thread: Thread? = null

    @SuppressLint("MissingPermission") // Caller checks RECORD_AUDIO before starting a Live session.
    fun start() {
        if (running) return
        val minBuffer = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val record = AudioRecord(
            MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE,
            AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(minBuffer, CHUNK * 4),
        )
        check(record.state == AudioRecord.STATE_INITIALIZED) { "Microphone unavailable" }
        if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(record.audioSessionId)?.enabled = true
        if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(record.audioSessionId)?.enabled = true
        running = true
        thread = Thread({
            val buffer = ByteArray(CHUNK)
            record.startRecording()
            try {
                while (running) {
                    val read = record.read(buffer, 0, buffer.size)
                    if (read > 0) {
                        VoiceLevels.user = VoiceLevels.fromRms(BargeInGate.rms(buffer.copyOf(read)))
                        onChunk(buffer, read)
                    }
                }
            } finally {
                VoiceLevels.user = 0f
                record.stop()
                record.release()
            }
        }, "kural-mic").apply { start() }
    }

    fun stop() {
        running = false
        thread?.join(500)
        thread = null
    }

    private companion object {
        const val RATE = 16_000
        const val CHUNK = 3_200 // 100 ms of 16-bit mono at 16 kHz
    }
}

/** Plays Gemini's 24 kHz PCM16 replies. Knows when it is speaking so the mic can stay quiet (no echo loop). */
class LivePlayer {
    private val queue = LinkedBlockingQueue<ByteArray>()
    @Volatile private var running = true
    @Volatile private var lastAudioAt = 0L
    private var framesWritten = 0L

    private val track = AudioTrack.Builder()
        .setAudioAttributes(AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_ASSISTANT)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
        .setAudioFormat(AudioFormat.Builder()
            .setSampleRate(RATE).setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
            .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
        .setBufferSizeInBytes(maxOf(AudioTrack.getMinBufferSize(RATE, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT), RATE))
        .setTransferMode(AudioTrack.MODE_STREAM)
        .build()

    private val writer = Thread({
        track.play()
        while (running) {
            val chunk = queue.poll(100, TimeUnit.MILLISECONDS)
            if (chunk == null) {
                VoiceLevels.kural = 0f
                continue
            }
            // Chunks are written in ~20 ms slices so the waveform follows the voice as it plays, not in bursts.
            var offset = 0
            while (offset < chunk.size) {
                val n = minOf(SLICE, chunk.size - offset)
                VoiceLevels.kural = VoiceLevels.fromRms(BargeInGate.rms(chunk.copyOfRange(offset, offset + n)))
                track.write(chunk, offset, n)
                offset += n
            }
            synchronized(this) { framesWritten += chunk.size / 2 }
            lastAudioAt = System.currentTimeMillis()
        }
    }, "kural-speaker").apply { start() }

    fun play(pcm: ByteArray) = queue.offer(pcm)

    /** True while audio is queued or still coming out of the speaker (plus a short tail for room echo). */
    fun isSpeaking(): Boolean {
        if (queue.isNotEmpty()) return true
        val pending = synchronized(this) { framesWritten - (track.playbackHeadPosition.toLong() and 0xFFFFFFFFL) }
        return pending > RATE / 20 || System.currentTimeMillis() - lastAudioAt < 400
    }

    /** Barge-in or interruption: drop whatever has not been played. */
    fun clear() {
        queue.clear()
        VoiceLevels.kural = 0f
        track.pause()
        track.flush()
        synchronized(this) { framesWritten = 0 }
        track.play()
    }

    fun release() {
        running = false
        writer.join(500)
        track.release()
    }

    private companion object {
        const val RATE = 24_000
        const val SLICE = 960 // 20 ms of 24 kHz PCM16
    }
}
