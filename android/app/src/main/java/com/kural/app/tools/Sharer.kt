package com.kural.app.tools

import com.kural.app.contacts.ResolvedContact

/**
 * How a confirmed photo or message leaves the phone. The MVP uses Android's share sheet
 * ([com.kural.app.tools.AndroidSharer]); a direct messaging integration can replace it here
 * without touching the tools, the router or the planner.
 */
interface Sharer {
    fun sharePhoto(photo: CapturedPhoto, to: ResolvedContact)
    fun shareText(text: String, to: ResolvedContact)
}
