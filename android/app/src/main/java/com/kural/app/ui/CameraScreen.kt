package com.kural.app.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.view.PreviewView
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.kural.app.camera.KuralCameraController
import com.kural.app.debug.KuralLog
import kotlinx.coroutines.launch

/** Kural's own full-screen camera: big preview, one big button, plain status text. */
@Composable
fun CameraScreen(onCaptured: (String) -> Unit, onCancel: () -> Unit) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val scope = rememberCoroutineScope()
    val controller = remember { KuralCameraController(context) }
    val previewView = remember { PreviewView(context).apply { scaleType = PreviewView.ScaleType.FILL_CENTER } }

    var granted by remember {
        mutableStateOf(ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED)
    }
    var asked by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("Camera தயாராகுது…") }
    var ready by remember { mutableStateOf(false) }
    var capturing by remember { mutableStateOf(false) }
    var back by remember { mutableStateOf(true) }

    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        granted = it
        asked = true
    }
    LaunchedEffect(Unit) { if (!granted) permission.launch(Manifest.permission.CAMERA) }

    LaunchedEffect(granted, back) {
        if (!granted) return@LaunchedEffect
        ready = false
        val ok = runCatching { controller.bind(owner, previewView, preferBack = back) }.getOrElse {
            KuralLog.event("camera_bind_failed", "error" to it.javaClass.simpleName)
            false
        }
        ready = ok
        status = if (ok) "பெரிய பட்டனை அழுத்துங்க" else "Camera கிடைக்கல"
    }
    DisposableEffect(Unit) { onDispose { controller.unbind() } }

    fun capture() {
        if (!ready || capturing) return
        capturing = true
        status = "எடுக்கிறேன்…"
        scope.launch {
            runCatching { controller.capturePhoto() }
                .onSuccess { onCaptured(it.toString()) }
                .onFailure {
                    KuralLog.event("capture_failed", "error" to it.javaClass.simpleName)
                    status = "Photo எடுக்கல. மறுபடி அழுத்துங்க."
                    capturing = false
                }
        }
    }

    Box(Modifier.fillMaxSize().background(Color.Black)) {
        if (granted) {
            AndroidView({ previewView }, Modifier.fillMaxSize())
        } else {
            Column(
                Modifier.align(Alignment.Center).padding(48.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(24.dp),
            ) {
                Text(
                    if (asked) "Camera அனுமதி இல்லாம photo எடுக்க முடியாது." else "Camera அனுமதி கேட்கிறேன்…",
                    color = Color.White, fontSize = 30.sp,
                )
                if (asked) {
                    Button(onClick = { permission.launch(Manifest.permission.CAMERA) }, Modifier.height(80.dp)) {
                        Text("அனுமதி கொடு", fontSize = 26.sp)
                    }
                }
            }
        }

        Text(
            status,
            color = Color.White,
            fontSize = 30.sp,
            modifier = Modifier
                .align(Alignment.TopCenter)
                .padding(top = 32.dp)
                .background(Color(0x99000000), RoundedCornerShape(16.dp))
                .padding(horizontal = 28.dp, vertical = 12.dp),
        )

        Row(
            Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(bottom = 40.dp, start = 40.dp, end = 40.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            OutlinedButton(
                onClick = onCancel,
                border = BorderStroke(2.dp, Color.White),
                modifier = Modifier.height(80.dp).width(200.dp),
            ) { Text("Cancel", color = Color.White, fontSize = 26.sp) }

            Box(
                Modifier
                    .size(150.dp)
                    .clip(CircleShape)
                    .border(8.dp, Color.White, CircleShape)
                    .padding(14.dp)
                    .clip(CircleShape)
                    .background(if (ready && !capturing) Terracotta else Color.Gray)
                    .clickable(enabled = ready && !capturing) { capture() }
                    .semantics {
                        role = Role.Button
                        contentDescription = "Take photo"
                    },
            )

            OutlinedButton(
                onClick = { back = !back },
                enabled = granted && !capturing,
                border = BorderStroke(2.dp, Color.White),
                modifier = Modifier.height(80.dp).width(200.dp),
            ) { Text("திருப்பு ⟲", color = Color.White, fontSize = 26.sp) }
        }
    }
}
