package com.kural.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import com.kural.app.UiState

/** What was said, as text, plus the keyboard for when speaking isn't possible. Off the home screen on purpose. */
@Composable
fun ConversationScreen(state: UiState, onSubmit: (String) -> Unit, onRunDemo: () -> Unit, onBack: () -> Unit) {
    var text by rememberSaveable { mutableStateOf("") }
    fun send() {
        if (text.isNotBlank()) {
            onSubmit(text)
            text = ""
        }
    }
    Column(Modifier.fillMaxSize().padding(horizontal = 32.dp, vertical = 20.dp).imePadding()) {
        ScreenHeader("Conversation", onBack)
        ConversationView(state.messages, Modifier.weight(1f).fillMaxWidth())
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            OutlinedTextField(
                value = text,
                onValueChange = { text = it },
                placeholder = { Text("Type here if you can't speak", style = MaterialTheme.typography.bodyLarge) },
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
