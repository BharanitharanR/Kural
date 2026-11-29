package com.kural.app.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.net.Uri
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.exifinterface.media.ExifInterface
import com.kural.app.tools.ConfirmationRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * A yes/no question for a sensitive action. Voice first: Kural asks aloud and the user answers "சரி" / "வேண்டாம்".
 * The buttons are hidden behind "Tap instead" for when speaking isn't possible.
 */
@Composable
fun ConfirmationCard(request: ConfirmationRequest, onAnswer: (Boolean) -> Unit) {
    var showButtons by remember(request) { mutableStateOf(false) }
    Card(
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        border = BorderStroke(3.dp, MaterialTheme.colorScheme.primary),
        shape = RoundedCornerShape(24.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(Modifier.padding(24.dp), verticalAlignment = Alignment.CenterVertically) {
            request.photoUri?.let { uri ->
                PhotoThumbnail(uri)
                androidx.compose.foundation.layout.Spacer(Modifier.width(24.dp))
            }
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(request.message, style = MaterialTheme.typography.headlineSmall)
                Text("🎤  சொல்லுங்க: “சரி” அல்லது “வேண்டாம்”", style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.primary)
                if (!showButtons) {
                    TextButton(onClick = { showButtons = true }) { Text("Tap instead", style = MaterialTheme.typography.bodyMedium) }
                } else Row(horizontalArrangement = Arrangement.spacedBy(20.dp)) {
                    Button(
                        onClick = { onAnswer(true) },
                        colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.secondary),
                        modifier = Modifier.height(72.dp).weight(1f),
                    ) { Text(request.confirmLabel, style = MaterialTheme.typography.labelLarge) }
                    OutlinedButton(
                        onClick = { onAnswer(false) },
                        border = BorderStroke(2.dp, MaterialTheme.colorScheme.onSurfaceVariant),
                        modifier = Modifier.height(72.dp).weight(1f),
                    ) { Text("Cancel", style = MaterialTheme.typography.labelLarge) }
                }
            }
        }
    }
}

@Composable
private fun PhotoThumbnail(uri: String) {
    val context = LocalContext.current
    val bitmap by produceState<Bitmap?>(null, uri) {
        value = withContext(Dispatchers.IO) {
            runCatching {
                val resolver = context.contentResolver
                val options = BitmapFactory.Options().apply { inSampleSize = 8 }
                val raw = resolver.openInputStream(Uri.parse(uri))?.use { BitmapFactory.decodeStream(it, null, options) }
                    ?: return@runCatching null
                val degrees = resolver.openInputStream(Uri.parse(uri))?.use { ExifInterface(it).rotationDegrees } ?: 0
                if (degrees == 0) raw
                else Bitmap.createBitmap(raw, 0, 0, raw.width, raw.height, Matrix().apply { postRotate(degrees.toFloat()) }, true)
            }.getOrNull()
        }
    }
    bitmap?.let {
        Image(
            it.asImageBitmap(), contentDescription = "Captured photo",
            contentScale = ContentScale.Crop,
            modifier = Modifier.width(200.dp).heightIn(max = 200.dp).clip(RoundedCornerShape(16.dp)),
        )
    }
}
