package com.kural.app.tools

/** A photo Kural took, as a content:// URI string. Kural never hands out file paths. */
data class CapturedPhoto(val uri: String)

/** Opens Kural's own camera and returns the photo, or null if the user backed out. */
fun interface PhotoCapturer {
    suspend fun capturePhoto(): CapturedPhoto?
}

/** Carries the photo from capture_photo to send_photo within one plan. */
class PhotoSession {
    @Volatile
    var lastPhoto: CapturedPhoto? = null
}
