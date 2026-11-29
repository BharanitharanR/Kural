package com.kural.app

import android.Manifest
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.kural.app.ui.CameraScreen
import com.kural.app.ui.DebugScreen
import com.kural.app.ui.ConversationScreen
import com.kural.app.ui.KuralScreen
import com.kural.app.ui.KuralTheme
import com.kural.app.ui.SettingsScreen
import com.kural.app.ui.SetupScreen

class MainActivity : ComponentActivity() {

    private val vm: KuralViewModel by viewModels()

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        vm.acceptDevLiveToken(intent.getStringExtra(EXTRA_LIVE_TOKEN))
    }

    companion object {
        /** Debug builds only; see docs/mint_live_token.sh. */
        const val EXTRA_LIVE_TOKEN = "live_token"
    }

    override fun onStart() {
        super.onStart()
        vm.onForeground()
    }

    override fun onStop() {
        vm.onBackground()
        super.onStop()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        vm.acceptDevLiveToken(intent?.getStringExtra(EXTRA_LIVE_TOKEN))
        if (Build.VERSION.SDK_INT >= 33) {
            registerForActivityResult(ActivityResultContracts.RequestPermission()) {}
                .launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        setContent {
            KuralTheme {
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    val state by vm.state.collectAsStateWithLifecycle()
                    val home = { vm.open(Screen.HOME) }

                    BackHandler(enabled = state.cameraOpen || state.screen != Screen.HOME) {
                        if (state.cameraOpen) vm.onCameraCancelled() else home()
                    }
                    // On the home screen, BACK hides Kural instead of closing it, so the conversation survives.
                    BackHandler(enabled = !state.cameraOpen && state.screen == Screen.HOME) {
                        moveTaskToBack(true)
                    }

                    when {
                        state.cameraOpen -> CameraScreen(onCaptured = vm::onPhotoCaptured, onCancel = vm::onCameraCancelled)
                        state.screen == Screen.SETUP -> SetupScreen(vm.relationships, vm::saveRelationships, home)
                        state.screen == Screen.SETTINGS ->
                            SettingsScreen(vm.prefs, vm::testBackend, onChanged = vm::refreshSettings, onBack = home)
                        state.screen == Screen.DEBUG -> DebugScreen(vm.trace, vm.prefs, home)
                        state.screen == Screen.CONVERSATION ->
                            ConversationScreen(state, onSubmit = vm::submit, onRunDemo = vm::runDemo, onBack = home)
                        else -> KuralScreen(
                            state = state,
                            onMic = vm::startListening,
                            onMicPermissionGranted = vm::onForeground,
                            onConfirm = vm::answerConfirmation,
                            onOpen = vm::open,
                            onDismissMission = vm::dismissMission,
                            onChooseOption = vm::chooseOption,
                            onToggleMute = vm::toggleMute,
                        )
                    }
                }
            }
        }
    }
}
