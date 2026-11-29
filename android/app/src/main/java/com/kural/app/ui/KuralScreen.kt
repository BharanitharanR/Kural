package com.kural.app.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.kural.app.Screen
import com.kural.app.UiState
import com.kural.app.live.LiveState

/** Home: KURAL, "Tell me what you want.", the conversation, one big mic, a text box. */
@Composable
fun KuralScreen(
    state: UiState,
    onSubmit: (String) -> Unit,
    onMic: () -> Unit,
    onConfirm: (Boolean) -> Unit,
    onOpen: (Screen) -> Unit,
    onRunDemo: () -> Unit,
) {
    val context = LocalContext.current
    var text by rememberSaveable { mutableStateOf("") }
    var micDenied by remember { mutableStateOf(false) }
    // Voice first: the keyboard is only for when speaking isn't possible.
    var typing by rememberSaveable { mutableStateOf(!state.voiceAvailable) }
    val micPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        micDenied = !granted
        if (granted) onMic()
    }

    fun mic() {
        val granted = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED
        if (granted) onMic() else micPermission.launch(Manifest.permission.RECORD_AUDIO)
    }

    fun send() {
        if (text.isNotBlank()) {
            onSubmit(text)
            text = ""
        }
    }

    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(
            Modifier.widthIn(max = 1100.dp).fillMaxSize().padding(horizontal = 32.dp, vertical = 20.dp).imePadding(),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("KURAL", style = MaterialTheme.typography.displaySmall, color = MaterialTheme.colorScheme.primary)
                    Text("Tell me what you want. · என்ன வேணும்னு சொல்லுங்க.",
                        style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                if (state.demoMode) {
                    Text("DEMO", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 18.sp,
                        modifier = Modifier.background(Leaf, RoundedCornerShape(8.dp)).padding(horizontal = 14.dp, vertical = 6.dp))
                    Spacer(Modifier.padding(6.dp))
                }
                TextButton(onClick = { onOpen(Screen.SETUP) }) { Text("People", fontSize = 20.sp) }
                TextButton(onClick = { onOpen(Screen.SETTINGS) }) { Text("Settings", fontSize = 20.sp) }
                if (state.showDebug) TextButton(onClick = { onOpen(Screen.DEBUG) }) { Text("Debug", fontSize = 20.sp) }
            }

            ConversationView(state.messages, Modifier.weight(1f).fillMaxWidth())

            state.pendingConfirmation?.let { request ->
                ConfirmationCard(request, onConfirm)
                Spacer(Modifier.height(16.dp))
            }

            Row(
                Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(24.dp),
            ) {
                VoiceButton(
                    listening = state.listening,
                    enabled = state.voiceAvailable && !state.cameraOpen,
                    onClick = ::mic,
                )
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    val hint = when {
                        state.live == LiveState.CONNECTING -> "இணைக்கிறேன்…"
                        state.live == LiveState.LISTENING -> "கேட்கிறேன்… பேசுங்க. நிறுத்த mic-ஐ அழுத்துங்க"
                        state.listening -> state.partialSpeech ?: "கேட்கிறேன்… பேசுங்க"
                        !state.voiceAvailable -> "Voice not available on this tablet — type below"
                        micDenied -> "Microphone permission needed for voice"
                        state.busy && state.pendingConfirmation == null -> "யோசிக்கிறேன்…"
                        !state.hasPeople -> "Mic-ஐ அழுத்தி சொல்லுங்க: \"என் மகன் பெயர் …, நம்பர் …\""
                        else -> "Mic-ஐ அழுத்தி பேசுங்க"
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        if (state.busy && state.pendingConfirmation == null && !state.listening) {
                            CircularProgressIndicator(Modifier.height(28.dp).padding(end = 12.dp))
                        }
                        Text(hint, style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    if (!typing) {
                        TextButton(onClick = { typing = true }) { Text("⌨  Type instead", fontSize = 18.sp) }
                    }
                    if (typing) Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        OutlinedTextField(
                            value = text,
                            onValueChange = { text = it },
                            placeholder = { Text("Type command here", style = MaterialTheme.typography.bodyLarge) },
                            textStyle = MaterialTheme.typography.bodyLarge,
                            singleLine = true,
                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                            keyboardActions = KeyboardActions(onSend = { send() }),
                            modifier = Modifier.weight(1f),
                        )
                        Button(onClick = ::send, modifier = Modifier.height(64.dp)) {
                            Text("RUN", style = MaterialTheme.typography.labelLarge)
                        }
                        if (state.demoMode) {
                            Button(onClick = onRunDemo, enabled = !state.busy, modifier = Modifier.height(64.dp)) {
                                Text("▶ Demo", style = MaterialTheme.typography.labelLarge)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun ScreenHeader(title: String, onBack: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        TextButton(onClick = onBack) { Text("← Back", fontSize = 22.sp) }
        Spacer(Modifier.padding(8.dp))
        Text(title, style = MaterialTheme.typography.headlineSmall)
    }
}
