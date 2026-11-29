package com.kural.app

import com.kural.app.contacts.ResolvedContact
import com.kural.app.tools.CapturedPhoto
import com.kural.app.tools.ConfirmationGate
import com.kural.app.tools.ConfirmationRequest
import com.kural.app.tools.PhotoCapturer
import com.kural.app.tools.Sharer

class FakeSharer : Sharer {
    val photos = mutableListOf<Pair<CapturedPhoto, ResolvedContact>>()
    val texts = mutableListOf<Pair<String, ResolvedContact>>()
    override fun sharePhoto(photo: CapturedPhoto, to: ResolvedContact) { photos += photo to to }
    override fun shareText(text: String, to: ResolvedContact) { texts += text to to }
}

class FakeCapturer(private val photo: CapturedPhoto? = CapturedPhoto("content://com.kural.app.photos/photos/test.jpg")) : PhotoCapturer {
    var calls = 0
    override suspend fun capturePhoto(): CapturedPhoto? { calls++; return photo }
}

class RecordingGate(private val answer: Boolean) : ConfirmationGate {
    val requests = mutableListOf<ConfirmationRequest>()
    override suspend fun confirm(request: ConfirmationRequest): Boolean { requests += request; return answer }
}
