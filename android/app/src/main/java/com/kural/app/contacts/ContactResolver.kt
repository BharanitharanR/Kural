package com.kural.app.contacts

data class ResolvedContact(
    val relationship: RelationshipId,
    val name: String,
    val phone: String?,
) {
    /** e.g. "உங்க மகனுக்கு (Bharani)". */
    val tamilTo: String get() = "உங்க ${relationship.tamilDative} ($name)"
}

/**
 * Turns a planner's relationship id ("son") into a real person.
 * In demo mode every relationship resolves to the one demo recipient, so a demo can never
 * reach a real family contact.
 */
class ContactResolver(
    private val store: RelationshipStore,
    private val demoMode: () -> Boolean,
    private val demoRecipientName: () -> String,
) {
    fun resolve(id: String): ResolvedContact? {
        val relationship = RelationshipId.fromId(id) ?: return null
        if (demoMode()) return ResolvedContact(relationship, demoRecipientName(), phone = null)
        val entry = store.get(relationship) ?: return null
        return ResolvedContact(relationship, entry.name, entry.phone)
    }

    /** Ids the planner may use as a recipient right now. */
    fun configuredIds(): Set<String> =
        if (demoMode()) RelationshipId.entries.map { it.id }.toSet()
        else store.all().keys.map { it.id }.toSet()

    /** Names only, keyed by id. This is all the planner server ever learns about the user's people. */
    fun namesForPlanner(): Map<String, String> =
        configuredIds().associateWith { resolve(it)?.name.orEmpty() }
}
