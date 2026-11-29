package com.kural.app.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.heightIn
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.kural.app.missions.MissionView

/** Progress of a backend mission: what Kural's server is doing right now, in big plain text. */
@Composable
fun MissionCard(mission: MissionView, onDismiss: () -> Unit, onChoose: (String) -> Unit = {}) {
    var showButtons by remember(mission.missionId, mission.choosing) { mutableStateOf(false) }
    val (label, color) = when (mission.status) {
        "searching" -> "தேடறேன்…" to MaterialTheme.colorScheme.primary
        "calling" -> "Call பண்றேன்…" to MaterialTheme.colorScheme.primary
        "messaging" -> "WhatsApp அனுப்பறேன்…" to MaterialTheme.colorScheme.primary
        "waiting" -> "பதிலுக்கு காத்திருக்கேன்…" to MaterialTheme.colorScheme.primary
        "choosing" -> "எதை கூப்பிடட்டும்?" to MaterialTheme.colorScheme.primary
        "done" -> "முடிஞ்சது ✓" to Leaf
        "failed" -> "முடியல" to Terracotta
        else -> mission.status to MaterialTheme.colorScheme.primary
    }
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = Mist),
        border = BorderStroke(2.dp, color),
    ) {
        Column(Modifier.padding(20.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (!mission.finished) CircularProgressIndicator(Modifier.size(28.dp).padding(end = 4.dp), strokeWidth = 3.dp)
                Spacer(Modifier.padding(4.dp))
                Column(Modifier.weight(1f)) {
                    Text(mission.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Text(label, color = color, fontSize = 22.sp, fontWeight = FontWeight.SemiBold)
                }
                TextButton(onClick = onDismiss) { Text(if (mission.finished) "சரி" else "மறை", fontSize = 20.sp) }
            }
            if (mission.choosing) {
                // Voice first: the options are read out; the user says "ரெண்டு", a name, or "நீங்களே".
                mission.options.forEach { option ->
                    Text("${option.index}.  ${option.label}", fontSize = 24.sp, modifier = Modifier.padding(top = 10.dp))
                }
                Text("🎤  சொல்லுங்க: “ஒன்னு”, “ரெண்டு”, “மூணு”, அல்லது “நீங்களே”", fontSize = 20.sp,
                    color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(top = 14.dp))
                if (!showButtons) {
                    TextButton(onClick = { showButtons = true }) { Text("Tap instead", fontSize = 16.sp) }
                } else {
                    mission.options.forEach { option ->
                        Button(
                            onClick = { onChoose(option.index.toString()) },
                            modifier = Modifier.fillMaxWidth().padding(top = 10.dp).heightIn(min = 56.dp),
                        ) { Text("${option.index}.  ${option.name}", fontSize = 20.sp) }
                    }
                    OutlinedButton(
                        onClick = { onChoose("auto") },
                        modifier = Modifier.fillMaxWidth().padding(top = 10.dp).heightIn(min = 56.dp),
                    ) { Text("நீங்களே தேர்ந்தெடுங்க", fontSize = 20.sp) }
                }
                return@Column
            }
            mission.steps.forEach { step ->
                Text("• $step", style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(top = 6.dp))
            }
            mission.summary?.let {
                Spacer(Modifier.height(10.dp))
                Text(it, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            }
        }
    }
}
