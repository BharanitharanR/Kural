package com.kural.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.kural.app.storage.PlannerMode
import com.kural.app.storage.PreferencesStore
import com.kural.app.storage.VoiceEngine
import kotlinx.coroutines.launch

/** Developer/caregiver settings: planner server URL, planner mode, demo mode, voice. */
@Composable
fun SettingsScreen(prefs: PreferencesStore, testBackend: suspend () -> Boolean, onChanged: () -> Unit, onBack: () -> Unit) {
    val scope = rememberCoroutineScope()
    var url by remember { mutableStateOf(prefs.backendUrl) }
    var health by remember { mutableStateOf<String?>(null) }
    var mode by remember { mutableStateOf(prefs.plannerMode) }
    var demo by remember { mutableStateOf(prefs.demoMode) }
    var demoName by remember { mutableStateOf(prefs.demoRecipientName) }
    var language by remember { mutableStateOf(prefs.voiceLanguage) }
    var speak by remember { mutableStateOf(prefs.speakReplies) }
    var engine by remember { mutableStateOf(prefs.voiceEngine) }
    var liveModel by remember { mutableStateOf(prefs.liveModel) }
    var devToken by remember { mutableStateOf(prefs.liveDevToken) }
    var debug by remember { mutableStateOf(prefs.showDebugPanel) }

    fun commit() {
        prefs.backendUrl = url
        prefs.plannerMode = mode
        prefs.demoMode = demo
        prefs.demoRecipientName = demoName.ifBlank { "Demo contact" }
        prefs.voiceLanguage = language
        prefs.speakReplies = speak
        prefs.voiceEngine = engine
        prefs.liveModel = liveModel
        prefs.liveDevToken = devToken
        prefs.showDebugPanel = debug
        onChanged()
    }

    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(32.dp),
        verticalArrangement = Arrangement.spacedBy(18.dp)) {
        ScreenHeader("Settings", onBack = { commit(); onBack() })

        Text("Planner server (KURAL_BACKEND_URL)", style = MaterialTheme.typography.titleLarge)
        Text("Your computer's LAN address, e.g. http://192.168.1.20:8000 — not localhost.",
            style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            OutlinedTextField(
                value = url, onValueChange = { url = it; health = null }, singleLine = true,
                textStyle = MaterialTheme.typography.bodyLarge,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                modifier = Modifier.weight(1f),
            )
            Button(onClick = {
                prefs.backendUrl = url
                health = "Checking…"
                scope.launch { health = if (testBackend()) "✓ Connected" else "✗ Not reachable" }
            }, modifier = Modifier.height(64.dp)) { Text("Test") }
        }
        health?.let { Text(it, style = MaterialTheme.typography.bodyLarge) }

        HorizontalDivider()
        Text("Planner", style = MaterialTheme.typography.titleLarge)
        PlannerMode.entries.forEach { option ->
            Row(
                Modifier.fillMaxWidth().selectable(selected = mode == option, onClick = { mode = option }).padding(4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                RadioButton(selected = mode == option, onClick = { mode = option })
                Text(option.label, style = MaterialTheme.typography.bodyLarge)
            }
        }

        HorizontalDivider()
        ToggleRow("Demo mode", "Deterministic on-device plan; every recipient becomes the demo contact.", demo) { demo = it }
        if (demo) {
            OutlinedTextField(
                value = demoName, onValueChange = { demoName = it }, singleLine = true,
                label = { Text("Demo recipient name") }, textStyle = MaterialTheme.typography.bodyLarge,
                modifier = Modifier.fillMaxWidth(),
            )
        }

        HorizontalDivider()
        Text("Voice", style = MaterialTheme.typography.titleLarge)
        VoiceEngine.entries.forEach { option ->
            Row(
                Modifier.fillMaxWidth().selectable(selected = engine == option, onClick = { engine = option }).padding(4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                RadioButton(selected = engine == option, onClick = { engine = option })
                Text(option.label, style = MaterialTheme.typography.bodyLarge)
            }
        }
        if (engine == VoiceEngine.GEMINI_LIVE) {
            OutlinedTextField(
                value = liveModel, onValueChange = { liveModel = it }, singleLine = true,
                label = { Text("Gemini Live model") }, textStyle = MaterialTheme.typography.bodyLarge,
                modifier = Modifier.fillMaxWidth(),
            )
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    if (devToken.isNullOrBlank()) "Live token: from the backend (POST /v1/live-token)"
                    else "Live token: developer token set (${devToken!!.length} chars)",
                    style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f),
                )
                if (!devToken.isNullOrBlank()) {
                    androidx.compose.material3.OutlinedButton(onClick = { devToken = null }) { Text("Clear") }
                }
            }
        }

        HorizontalDivider()
        Text("Voice language (Android recogniser only)", style = MaterialTheme.typography.titleLarge)
        listOf("ta-IN" to "தமிழ் / Tanglish", "en-IN" to "English (India)", "hi-IN" to "हिन्दी").forEach { (tag, label) ->
            Row(
                Modifier.fillMaxWidth().selectable(selected = language == tag, onClick = { language = tag }).padding(4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                RadioButton(selected = language == tag, onClick = { language = tag })
                Text(label, style = MaterialTheme.typography.bodyLarge)
            }
        }
        ToggleRow("Speak replies aloud", "Uses the tablet's text-to-speech voice when one exists.", speak) { speak = it }
        ToggleRow("Developer panel", "Shows the planner → validator → tools trace.", debug) { debug = it }

        Button(onClick = { commit(); onBack() }, modifier = Modifier.fillMaxWidth().height(80.dp)) {
            Text("Save", style = MaterialTheme.typography.labelLarge)
        }
    }
}

@Composable
private fun ToggleRow(title: String, detail: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleLarge)
            Text(detail, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Switch(checked = checked, onCheckedChange = onChange)
    }
}
