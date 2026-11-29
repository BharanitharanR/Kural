package com.kural.app.tools

import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.kural.app.R
import com.kural.app.contacts.ResolvedContact
import java.time.LocalDateTime
import java.time.ZoneId

/** Hands photos and text to Android's share sheet. No WhatsApp automation. */
class AndroidSharer(private val context: Context) : Sharer {

    override fun sharePhoto(photo: CapturedPhoto, to: ResolvedContact) {
        val uri = Uri.parse(photo.uri)
        val send = Intent(Intent.ACTION_SEND).apply {
            type = "image/jpeg"
            putExtra(Intent.EXTRA_STREAM, uri)
            clipData = ClipData.newRawUri("photo", uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            to.phone?.let { putExtra("address", it) } // honoured by SMS/MMS apps
        }
        start(send, "${to.name}-க்கு அனுப்ப app-ஐ தேர்ந்தெடுங்க")
    }

    override fun shareText(text: String, to: ResolvedContact) {
        val send = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, text)
            to.phone?.let { putExtra("address", it) }
        }
        start(send, "${to.name}-க்கு அனுப்ப app-ஐ தேர்ந்தெடுங்க")
    }

    private fun start(send: Intent, title: String) {
        // Android tells ShareChosenReceiver which app the user picked; Kural never sees whether they pressed Send there.
        val picked = PendingIntent.getBroadcast(
            context, 7, Intent(context, ShareChosenReceiver::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or
                (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0),
        )
        val chooser = Intent.createChooser(send, title, picked.intentSender).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        context.startActivity(chooser)
    }
}

/** Which app the user picked in the share sheet. Collected by the ViewModel to report honestly. */
object ShareEvents {
    val picked = kotlinx.coroutines.flow.MutableSharedFlow<String>(extraBufferCapacity = 4)
}

class ShareChosenReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        @Suppress("DEPRECATION")
        val component = intent.getParcelableExtra<android.content.ComponentName>(Intent.EXTRA_CHOSEN_COMPONENT) ?: return
        val label = runCatching {
            val pm = context.packageManager
            pm.getApplicationLabel(pm.getApplicationInfo(component.packageName, 0)).toString()
        }.getOrDefault(component.packageName)
        ShareEvents.picked.tryEmit(label)
    }
}

/** Opens installed apps by label, with a few common spoken aliases and safe web fallbacks. */
class AndroidAppLauncher(private val context: Context) : AppLauncher {

    override fun launch(appName: String): String? {
        val wanted = normalize(appName)
        if (wanted.isEmpty()) return null
        val pm = context.packageManager
        val launchable = pm.queryIntentActivities(
            Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0,
        ).filter { it.activityInfo.packageName != context.packageName }

        val names = setOf(wanted) + (ALIASES[wanted] ?: emptyList())
        val match = launchable.firstOrNull { normalize(it.loadLabel(pm).toString()) in names }
            ?: launchable.firstOrNull { info -> names.any { normalize(info.loadLabel(pm).toString()).contains(it) } }

        if (match != null) {
            val intent = pm.getLaunchIntentForPackage(match.activityInfo.packageName) ?: return null
            context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return match.loadLabel(pm).toString()
        }
        // Fixed, phone-owned URLs only; the planner never supplies a URL.
        val web = WEB_FALLBACKS[wanted] ?: return null
        return if (openUrl(context, web)) "$appName (web)" else null
    }

    private fun normalize(s: String) = s.lowercase().replace(Regex("[^\\p{L}\\p{N}]"), "")

    private companion object {
        val ALIASES = mapOf(
            "youtube" to listOf("youtube", "youtubekids"),
            "maps" to listOf("maps", "googlemaps", "heremaps", "herewego"),
            "gallery" to listOf("photos", "gallery", "amazonphotos"),
            "photos" to listOf("photos", "gallery", "amazonphotos"),
            "camera" to listOf("camera"),
            "browser" to listOf("silkbrowser", "chrome", "browser"),
            "settings" to listOf("settings"),
            "clock" to listOf("clock", "alarms"),
        )
        val WEB_FALLBACKS = mapOf(
            "youtube" to "https://m.youtube.com",
            "maps" to "https://www.google.com/maps",
        )
    }
}

/** geo: intent first; a maps web search in the browser when no map app is installed (common on Fire). */
class AndroidNavigator(private val context: Context) : Navigator {
    override fun navigateTo(destination: String): Boolean {
        val geo = Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=" + Uri.encode(destination)))
        if (geo.resolveActivity(context.packageManager) != null) {
            context.startActivity(geo.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return true
        }
        return openUrl(context, "https://www.google.com/maps/search/?api=1&query=" + Uri.encode(destination))
    }
}

private fun openUrl(context: Context, url: String): Boolean {
    val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    if (intent.resolveActivity(context.packageManager) == null) return false
    context.startActivity(intent)
    return true
}

/** Uses AlarmManager + a notification, which works on Fire OS without a Google clock app. */
class AndroidReminderScheduler(private val context: Context) : ReminderScheduler {

    override fun schedule(at: LocalDateTime, text: String) {
        val triggerAt = at.atZone(ZoneId.systemDefault()).toInstant().toEpochMilli()
        val id = (triggerAt / 1000 % Int.MAX_VALUE).toInt()
        val intent = Intent(context, ReminderReceiver::class.java)
            .putExtra(ReminderReceiver.EXTRA_TEXT, text)
            .putExtra(ReminderReceiver.EXTRA_ID, id)
        val pending = PendingIntent.getBroadcast(
            context, id, intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val alarms = context.getSystemService(AlarmManager::class.java)
        val exactAllowed = Build.VERSION.SDK_INT < Build.VERSION_CODES.S || alarms.canScheduleExactAlarms()
        if (exactAllowed) {
            alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerAt, pending)
        } else {
            alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerAt, pending)
        }
    }
}

class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val text = intent.getStringExtra(EXTRA_TEXT) ?: "Reminder"
        val manager = context.getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, "Kural reminders", NotificationManager.IMPORTANCE_HIGH),
            )
        }
        val open = context.packageManager.getLaunchIntentForPackage(context.packageName)
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_kural)
            .setContentTitle("Kural நினைவூட்டல்")
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setAutoCancel(true)
            .apply {
                open?.let {
                    setContentIntent(PendingIntent.getActivity(context, 0, it, PendingIntent.FLAG_IMMUTABLE))
                }
            }
            .build()
        val canPost = Build.VERSION.SDK_INT < 33 ||
            context.checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
        if (canPost) NotificationManagerCompat.from(context).notify(intent.getIntExtra(EXTRA_ID, 1), notification)
    }

    companion object {
        const val EXTRA_TEXT = "text"
        const val EXTRA_ID = "id"
        private const val CHANNEL = "kural_reminders"
    }
}
