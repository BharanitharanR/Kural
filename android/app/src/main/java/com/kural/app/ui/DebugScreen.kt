package com.kural.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.kural.app.debug.TraceLog
import com.kural.app.debug.TraceStage
import com.kural.app.storage.PreferencesStore
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** User input ↓ planner request ↓ LLM response ↓ validated plan ↓ tool execution ↓ tool result. */
@Composable
fun DebugScreen(trace: TraceLog, prefs: PreferencesStore, onBack: () -> Unit) {
    val entries by trace.entries.collectAsState()
    val clock = SimpleDateFormat("HH:mm:ss", Locale.US)
    Column(Modifier.fillMaxSize().padding(32.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        ScreenHeader("Developer panel", onBack)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                "Planner: ${if (prefs.demoMode) "DEMO (on-device mock)" else prefs.plannerMode.label}   ·   Server: ${prefs.backendUrl}",
                style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f),
            )
            OutlinedButton(onClick = { trace.clear() }) { Text("Clear") }
        }
        LazyColumn(contentPadding = PaddingValues(bottom = 24.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            itemsIndexed(entries) { index, entry ->
                if (index > 0 && entry.stage != TraceStage.USER_INPUT) {
                    Text("↓", fontSize = 18.sp, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(start = 16.dp))
                }
                Column(
                    Modifier.fillMaxWidth()
                        .background(
                            if (entry.stage == TraceStage.ERROR) Color(0xFFFBE3DD) else Color.White,
                            RoundedCornerShape(12.dp),
                        )
                        .padding(14.dp),
                ) {
                    Text("${clock.format(Date(entry.atMillis))}  ${entry.stage.label.uppercase()}",
                        fontSize = 14.sp, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.primary)
                    Text(entry.detail, fontFamily = FontFamily.Monospace, fontSize = 15.sp)
                }
            }
        }
    }
}
