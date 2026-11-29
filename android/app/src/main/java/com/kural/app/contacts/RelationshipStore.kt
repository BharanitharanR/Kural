package com.kural.app.contacts

import com.kural.app.storage.KeyValueStore

/** The relationships a user can configure. The planner refers to people only by these ids. */
enum class RelationshipId(
    val id: String,
    val englishLabel: String,
    val tamilLabel: String,
    /** "to my son" form used in confirmations: உங்க மகனுக்கு அனுப்பட்டுமா? */
    val tamilDative: String,
) {
    SON("son", "Son", "மகன்", "மகனுக்கு"),
    DAUGHTER("daughter", "Daughter", "மகள்", "மகளுக்கு"),
    MOTHER("mother", "Mother", "அம்மா", "அம்மாவுக்கு"),
    FATHER("father", "Father", "அப்பா", "அப்பாவுக்கு"),
    WIFE("wife", "Wife", "மனைவி", "மனைவிக்கு"),
    HUSBAND("husband", "Husband", "கணவர்", "கணவருக்கு"),
    DOCTOR("doctor", "Doctor", "டாக்டர்", "டாக்டருக்கு"),
    EMERGENCY_CONTACT("emergency_contact", "Emergency contact", "அவசர தொடர்பு", "அவசர தொடர்புக்கு"),
    BROTHER("brother", "Brother", "சகோதரர்", "சகோதரருக்கு"),
    SISTER("sister", "Sister", "சகோதரி", "சகோதரிக்கு"),
    FRIEND("friend", "Friend", "நண்பர்", "நண்பருக்கு");

    companion object {
        fun fromId(id: String): RelationshipId? =
            entries.firstOrNull { it.id == id.trim().lowercase() }
    }
}

data class Relationship(val name: String, val phone: String?)

/** Stores the relationship book on the device only. */
class RelationshipStore(private val kv: KeyValueStore) {

    fun get(id: RelationshipId): Relationship? {
        val name = kv.getString("rel_${id.id}_name")?.takeIf { it.isNotBlank() } ?: return null
        val phone = kv.getString("rel_${id.id}_phone")?.takeIf { it.isNotBlank() }
        return Relationship(name, phone)
    }

    fun set(id: RelationshipId, relationship: Relationship?) {
        kv.putString("rel_${id.id}_name", relationship?.name?.trim()?.takeIf { it.isNotEmpty() })
        kv.putString("rel_${id.id}_phone", relationship?.phone?.trim()?.takeIf { it.isNotEmpty() })
    }

    fun all(): Map<RelationshipId, Relationship> =
        RelationshipId.entries.mapNotNull { id -> get(id)?.let { id to it } }.toMap()
}
