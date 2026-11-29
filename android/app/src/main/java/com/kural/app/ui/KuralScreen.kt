package com.kural.app.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.kural.app.Screen
import com.kural.app.UiState
import com.kural.app.live.LiveState

/**
 * Home: KURAL, a live voice waveform, and nothing to read or type. The mic opens by itself when Kural starts;
 * tapping the wave turns it off or on. Progress of a job and yes/no questions appear only while they matter.
 * The conversation text and the keyboard live on the Conversation screen.
 */
@Composable
fun KuralScreen(
    state: UiState,
    onMic: () -> Unit,
    onMicPermissionGranted: () -> Unit = {},
    onConfirm: (Boolean) -> Unit,
    onOpen: (Screen) -> Unit,
    onDismissMission: () -> Unit = {},
    onChooseOption: (String) -> Unit = {},
    onToggleMute: () -> Unit = {},
) {
    val context = LocalContext.current
    var micDenied by remember { mutableStateOf(false) }
    val micPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        micDenied = !granted
        if (granted) onMicPermissionGranted()
    }
    val listening = !state.muted && (state.live != LiveState.OFF || state.listening || state.wakeListening)

    fun toggleMic() {
        val granted = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED
        if (granted) onMic() else micPermission.launch(Manifest.permission.RECORD_AUDIO)
    }

    // Mic on by default. The app itself opens the voice session when it starts (and greets the user);
    // here we only make sure the mic permission is there the first time.
    LaunchedEffect(Unit) {
        val granted = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED
        if (state.voiceAvailable && !granted) micPermission.launch(Manifest.permission.RECORD_AUDIO)
    }

    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = 1100.dp).fillMaxSize().padding(horizontal = 32.dp, vertical = 20.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("KURAL", style = MaterialTheme.typography.displayMedium, color = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.weight(1f))
                if (state.demoMode) {
                    Text("DEMO", color = Leaf, fontSize = 18.sp, modifier = Modifier.padding(end = 12.dp))
                }
                TextButton(onClick = { onOpen(Screen.CONVERSATION) }) { Text("Conversation", fontSize = 18.sp) }
                TextButton(onClick = { onOpen(Screen.SETUP) }) { Text("People", fontSize = 18.sp) }
                TextButton(onClick = { onOpen(Screen.SETTINGS) }) { Text("Settings", fontSize = 18.sp) }
                if (state.showDebug) TextButton(onClick = { onOpen(Screen.DEBUG) }) { Text("Debug", fontSize = 18.sp) }
            }

            Column(
                Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                Spacer(Modifier.height(24.dp))
                Waveform(
                    listening = listening,
                    modifier = Modifier.fillMaxWidth().height(220.dp).clickable(
                        interactionSource = remember { MutableInteractionSource() }, indication = null,
                        enabled = state.voiceAvailable && !state.cameraOpen,
                    ) { toggleMic() },
                )
                Spacer(Modifier.height(12.dp))
                Text(
                    statusLine(state, micDenied),
                    style = MaterialTheme.typography.titleLarge,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    textAlign = TextAlign.Center,
                )
                Spacer(Modifier.height(20.dp))
                // Mute: mic fully off, even for the wake word, until tapped again.
                if (state.voiceAvailable) {
                    if (state.muted) {
                        Button(onClick = onToggleMute, modifier = Modifier.height(72.dp)) {
                            Text("🎤  Mic ஆன் பண்ணு", fontSize = 24.sp)
                        }
                    } else {
                        OutlinedButton(onClick = onToggleMute, modifier = Modifier.height(64.dp)) {
                            Text("🔇  Mute", fontSize = 22.sp)
                        }
                    }
                }
                Spacer(Modifier.height(24.dp))
                state.mission?.let { mission ->
                    MissionCard(mission, onDismissMission, onChooseOption)
                    Spacer(Modifier.height(16.dp))
                }
                state.pendingConfirmation?.let { request ->
                    ConfirmationCard(request, onConfirm)
                }
            }
        }
    }
}

private fun statusLine(state: UiState, micDenied: Boolean): String = when {
    micDenied -> "Mic அனுமதி வேணும். அலையை தொட்டு அனுமதிங்க."
    state.muted -> "Mute ஆகியிருக்கு. Mic ஆஃப்; யாரும் சொல்றதை கேட்கல."
    !state.voiceAvailable -> "இந்த tablet-ல voice இல்ல. Conversation-ல type பண்ணலாம்."
    state.live == LiveState.CONNECTING -> "இணைக்கிறேன்…"
    state.pendingConfirmation != null -> "சொல்லுங்க: “சரி” அல்லது “வேண்டாம்”"
    state.mission?.choosing == true -> "எதை கூப்பிடணும்னு சொல்லுங்க"
    state.wakeListening && state.live == LiveState.OFF -> "“${state.wakeWord}”ன்னு கூப்பிடுங்க"
    state.live == LiveState.LISTENING || state.listening ->
        if (!state.hasPeople) "சொல்லுங்க: “என் மகன் பெயர் …, நம்பர் …”" else "கேட்கிறேன்… பேசுங்க"
    else -> "பேச அலையை தொடுங்க"
}

@Composable
fun ScreenHeader(title: String, onBack: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        TextButton(onClick = onBack) { Text("← Back", fontSize = 22.sp) }
        Spacer(Modifier.padding(8.dp))
        Text(title, style = MaterialTheme.typography.headlineSmall)
    }
}
