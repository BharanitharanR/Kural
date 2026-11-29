package com.kural.app.camera

import android.content.Context
import android.net.Uri
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.lifecycle.LifecycleOwner
import kotlinx.coroutines.suspendCancellableCoroutine
import java.io.File
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlin.coroutines.suspendCoroutine

/**
 * Kural's own camera: preview + one-shot capture with CameraX.
 * Photos go to the app cache and leave only as content:// URIs through the FileProvider.
 */
class KuralCameraController(private val context: Context) {

    private var provider: ProcessCameraProvider? = null
    private var imageCapture: ImageCapture? = null

    /** Binds preview + capture to [owner]. Falls back to the other lens if one is missing. */
    suspend fun bind(owner: LifecycleOwner, previewView: PreviewView, preferBack: Boolean = true): Boolean {
        val cameraProvider = provider ?: awaitProvider().also { provider = it }
        val selectors = if (preferBack) {
            listOf(CameraSelector.DEFAULT_BACK_CAMERA, CameraSelector.DEFAULT_FRONT_CAMERA)
        } else {
            listOf(CameraSelector.DEFAULT_FRONT_CAMERA, CameraSelector.DEFAULT_BACK_CAMERA)
        }
        val selector = selectors.firstOrNull { runCatching { cameraProvider.hasCamera(it) }.getOrDefault(false) }
            ?: return false

        val preview = Preview.Builder().build().also { it.setSurfaceProvider(previewView.surfaceProvider) }
        val capture = ImageCapture.Builder()
            .setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY)
            .setTargetRotation(previewView.display?.rotation ?: 0)
            .build()
        cameraProvider.unbindAll()
        cameraProvider.bindToLifecycle(owner, selector, preview, capture)
        imageCapture = capture
        return true
    }

    fun hasBothCameras(): Boolean = provider?.let {
        runCatching { it.hasCamera(CameraSelector.DEFAULT_BACK_CAMERA) && it.hasCamera(CameraSelector.DEFAULT_FRONT_CAMERA) }
            .getOrDefault(false)
    } ?: false

    /** Takes one photo and returns its content URI. */
    suspend fun capturePhoto(): Uri {
        val capture = imageCapture ?: throw IllegalStateException("Camera is not ready")
        val dir = photoDir(context).apply { mkdirs() }
        deleteOldPhotos(context, keepNewest = 0)
        val file = File(dir, "kural_${System.currentTimeMillis()}.jpg")
        val options = ImageCapture.OutputFileOptions.Builder(file).build()
        return suspendCancellableCoroutine { cont ->
            capture.takePicture(options, ContextCompat.getMainExecutor(context),
                object : ImageCapture.OnImageSavedCallback {
                    override fun onImageSaved(output: ImageCapture.OutputFileResults) {
                        cont.resume(FileProvider.getUriForFile(context, "${context.packageName}.photos", file))
                    }

                    override fun onError(exception: ImageCaptureException) {
                        file.delete()
                        cont.resumeWithException(exception)
                    }
                })
        }
    }

    fun unbind() {
        provider?.unbindAll()
        imageCapture = null
    }

    private suspend fun awaitProvider(): ProcessCameraProvider = suspendCoroutine { cont ->
        val future = ProcessCameraProvider.getInstance(context)
        future.addListener({
            try {
                cont.resume(future.get())
            } catch (e: Exception) {
                cont.resumeWithException(e)
            }
        }, ContextCompat.getMainExecutor(context))
    }

    companion object {
        fun photoDir(context: Context) = File(context.cacheDir, "photos")

        /**
         * Kural keeps no photo library. Older photos are removed before each new capture and at start-up;
         * the newest is kept so the app it was shared to can still read it.
         */
        fun deleteOldPhotos(context: Context, keepNewest: Int = 1) {
            photoDir(context).listFiles()
                ?.sortedByDescending { it.lastModified() }
                ?.drop(keepNewest)
                ?.forEach { it.delete() }
        }
    }
}
