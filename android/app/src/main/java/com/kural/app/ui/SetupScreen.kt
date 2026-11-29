package com.kural.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.kural.app.contacts.Relationship
import com.kural.app.contacts.RelationshipId
import com.kural.app.contacts.RelationshipStore

/** Who is "my son", "அம்மா", "doctor"? Stored only on this tablet. */
@Composable
fun SetupScreen(store: RelationshipStore, onSave: (Map<RelationshipId, Relationship?>) -> Unit, onBack: () -> Unit) {
    val names = remember { mutableStateMapOf<RelationshipId, String>().apply { RelationshipId.entries.forEach { put(it, store.get(it)?.name.orEmpty()) } } }
    val phones = remember { mutableStateMapOf<RelationshipId, String>().apply { RelationshipId.entries.forEach { put(it, store.get(it)?.phone.orEmpty()) } } }

    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(32.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)) {
        ScreenHeader("உங்க மனிதர்கள் · Your people", onBack)
        Text(
            "Numbers stay on this tablet. The planner only ever sees the relationship and name.",
            style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        RelationshipId.entries.forEach { id ->
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                Text("${id.englishLabel}\n${id.tamilLabel}", style = MaterialTheme.typography.titleLarge,
                    modifier = Modifier.width(240.dp))
                OutlinedTextField(
                    value = names[id].orEmpty(), onValueChange = { names[id] = it },
                    label = { Text("Name") }, singleLine = true, textStyle = MaterialTheme.typography.bodyLarge,
                    modifier = Modifier.weight(1f),
                )
                OutlinedTextField(
                    value = phones[id].orEmpty(), onValueChange = { phones[id] = it },
                    label = { Text("Phone") }, singleLine = true, textStyle = MaterialTheme.typography.bodyLarge,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                    modifier = Modifier.weight(1f),
                )
            }
        }
        Button(
            onClick = {
                onSave(RelationshipId.entries.associateWith { id ->
                    names[id]?.trim()?.takeIf { it.isNotEmpty() }?.let { Relationship(it, phones[id]?.trim()) }
                })
            },
            modifier = Modifier.fillMaxWidth().height(80.dp),
        ) { Text("Save", style = MaterialTheme.typography.labelLarge) }
    }
}
