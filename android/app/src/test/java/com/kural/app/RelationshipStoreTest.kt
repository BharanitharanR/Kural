package com.kural.app

import com.kural.app.contacts.ContactResolver
import com.kural.app.contacts.Relationship
import com.kural.app.contacts.RelationshipId
import com.kural.app.contacts.RelationshipStore
import com.kural.app.storage.InMemoryKeyValueStore
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class RelationshipStoreTest {
    private val store = RelationshipStore(InMemoryKeyValueStore())

    @Test fun savesAndResolvesSon() {
        store.set(RelationshipId.SON, Relationship("Bharani", "+919876543210"))
        val resolver = ContactResolver(store, { false }, { "Demo" })
        val son = resolver.resolve("son")!!
        assertEquals("Bharani", son.name)
        assertEquals("+919876543210", son.phone)
        assertEquals(setOf("son"), resolver.configuredIds())
    }

    @Test fun blankNameClearsEntry() {
        store.set(RelationshipId.MOTHER, Relationship("Lakshmi", null))
        store.set(RelationshipId.MOTHER, Relationship("  ", null))
        assertNull(store.get(RelationshipId.MOTHER))
    }

    @Test fun unknownRelationshipResolvesToNull() {
        assertNull(ContactResolver(store, { false }, { "Demo" }).resolve("nephew"))
    }

    @Test fun plannerSeesNamesNeverPhones() {
        store.set(RelationshipId.SON, Relationship("Bharani", "+919876543210"))
        val names = ContactResolver(store, { false }, { "Demo" }).namesForPlanner()
        assertEquals(mapOf("son" to "Bharani"), names)
    }

    @Test fun demoModeRoutesEveryoneToDemoRecipientWithoutNumber() {
        store.set(RelationshipId.SON, Relationship("Bharani", "+919876543210"))
        val resolver = ContactResolver(store, { true }, { "Demo contact" })
        val son = resolver.resolve("son")!!
        assertEquals("Demo contact", son.name)
        assertNull(son.phone)
    }

    @Test fun maskingHidesPhonesNotDates() {
        assertEquals("+•• ••••• •••10", com.kural.app.debug.Privacy.maskPhones("+91 98765 43210"))
        assertEquals("now 2026-11-29T00:06:25", com.kural.app.debug.Privacy.maskPhones("now 2026-11-29T00:06:25"))
    }
}
