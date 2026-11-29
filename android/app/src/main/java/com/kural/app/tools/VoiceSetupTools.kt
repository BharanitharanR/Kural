package com.kural.app.tools

import com.kural.app.contacts.Relationship
import com.kural.app.contacts.RelationshipId
import com.kural.app.contacts.RelationshipStore
import com.kural.app.planner.ToolSpecs
import com.kural.app.storage.PreferencesStore

/** Turns a spoken/transcribed number into +<country><digits>. Null if it doesn't look like a phone number. */
object PhoneNumbers {
    fun normalize(raw: String): String? {
        val digits = raw.filter { it.isDigit() }
        val plus = raw.trim().startsWith("+")
        return when {
            plus && digits.length in 8..15 -> "+$digits"
            digits.length == 10 && digits.first() in '6'..'9' -> "+91$digits"       // Indian mobile
            digits.length == 11 && digits.startsWith("0") -> "+91${digits.drop(1)}"
            digits.length == 12 && digits.startsWith("91") -> "+$digits"
            else -> null
        }
    }

    /** "+919876543210" -> "98765 43210" for reading back; groups make digits easier to check. */
    fun spoken(phone: String): String {
        val local = if (phone.startsWith("+91")) phone.drop(3) else phone
        return if (local.length == 10) "${local.take(5)} ${local.drop(5)}" else local
    }

    fun masked(phone: String?): String = phone?.let { "…" + it.takeLast(2) } ?: "நம்பர் இல்ல"
}

/** "என் மகன் பெயர் Bharani, நம்பர் 98765 43210" → saved after the user confirms the read-back. */
class SaveContactTool(private val store: RelationshipStore) : PhoneTool {
    override val name = ToolSpecs.SAVE_CONTACT

    override fun precheck(arguments: Map<String, String>): String? = when {
        RelationshipId.fromId(arguments["relationship"].orEmpty()) == null -> "யார்னு புரியல (மகன், மகள், அம்மா…)."
        arguments["name"].isNullOrBlank() -> "பெயர் கேட்கல. மறுபடி சொல்லுங்க."
        arguments["phone"]?.takeIf { it.isNotBlank() }?.let { PhoneNumbers.normalize(it) == null } == true ->
            "நம்பர் சரியா கேட்கல. ஒவ்வொரு எண்ணா மறுபடி சொல்லுங்க."
        else -> null
    }

    override fun confirmationFor(arguments: Map<String, String>): ConfirmationRequest {
        val rel = RelationshipId.fromId(arguments["relationship"].orEmpty())
        val who = rel?.let { "உங்க ${it.tamilLabel}" } ?: "இவர்"
        val phone = arguments["phone"]?.let(PhoneNumbers::normalize)
        val number = phone?.let { ", நம்பர் ${PhoneNumbers.spoken(it)}" }.orEmpty()
        return ConfirmationRequest(
            tool = name,
            message = "$who: ${arguments["name"].orEmpty().trim()}$number. சேமிக்கட்டுமா?",
            recipientName = arguments["name"]?.trim(),
            confirmLabel = "சேமி",
        )
    }

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        val rel = RelationshipId.fromId(arguments["relationship"].orEmpty())
            ?: return ToolResult.Error("யார்னு புரியல (மகன், மகள், அம்மா…).")
        val personName = arguments["name"].orEmpty().trim().take(40)
        if (personName.isBlank()) return ToolResult.Error("பெயர் கேட்கல. மறுபடி சொல்லுங்க.")
        val phone = arguments["phone"]?.takeIf { it.isNotBlank() }?.let {
            PhoneNumbers.normalize(it) ?: return ToolResult.Error("நம்பர் சரியா கேட்கல. ஒவ்வொரு எண்ணா மறுபடி சொல்லுங்க.")
        }
        if (!arguments.isConfirmed()) return ToolResult.RequiresConfirmation(confirmationFor(arguments).message)
        val keepPhone = phone ?: store.get(rel)?.phone
        store.set(rel, Relationship(personName, keepPhone))
        return ToolResult.Success("உங்க ${rel.tamilLabel} $personName-ஐ சேமிச்சுட்டேன்.")
    }
}

class RemoveContactTool(private val store: RelationshipStore) : PhoneTool {
    override val name = ToolSpecs.REMOVE_CONTACT

    override fun confirmationFor(arguments: Map<String, String>): ConfirmationRequest {
        val rel = RelationshipId.fromId(arguments["relationship"].orEmpty())
        val who = rel?.let { r -> store.get(r)?.let { "உங்க ${r.tamilLabel} ${it.name}" } } ?: "இவரை"
        return ConfirmationRequest(tool = name, message = "$who-ஐ நீக்கட்டுமா?", confirmLabel = "நீக்கு")
    }

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        val rel = RelationshipId.fromId(arguments["relationship"].orEmpty())
            ?: return ToolResult.Error("யார்னு புரியல.")
        if (store.get(rel) == null) return ToolResult.Error("உங்க ${rel.tamilLabel} இன்னும் சேர்க்கப்படல.")
        if (!arguments.isConfirmed()) return ToolResult.RequiresConfirmation(confirmationFor(arguments).message)
        store.set(rel, null)
        return ToolResult.Success("உங்க ${rel.tamilLabel}-ஐ நீக்கிட்டேன்.")
    }
}

/** Reads the people list back. Numbers are masked: the planner never needs them in full. */
class ListContactsTool(private val store: RelationshipStore) : PhoneTool {
    override val name = ToolSpecs.LIST_CONTACTS

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        val all = store.all()
        if (all.isEmpty()) return ToolResult.Success("இன்னும் யாரையும் சேர்க்கல. உதாரணம்: 'என் மகன் பெயர் Bharani, நம்பர் …'.")
        return ToolResult.Success(all.entries.joinToString("; ") { (id, r) ->
            "${id.tamilLabel} (${id.id}): ${r.name}, ${PhoneNumbers.masked(r.phone)}"
        })
    }
}

/** "Demo mode on", "பேசாதே" (speak replies off). Only [ToolSpecs.VOICE_SETTINGS] can change. */
class SetSettingTool(private val prefs: PreferencesStore, private val onChanged: () -> Unit) : PhoneTool {
    override val name = ToolSpecs.SET_SETTING

    override fun confirmationFor(arguments: Map<String, String>): ConfirmationRequest {
        val on = parseOnOff(arguments["value"].orEmpty())
        val label = when (arguments["setting"]?.lowercase()) {
            "wake_word" -> "பெயர் சொல்லி கூப்பிடறது (${prefs.wakeWord})"
            "mute" -> "Mic-ஐ mute"
            "demo_mode" -> "Demo mode"
            "speak_replies" -> "பதிலை சத்தமா சொல்றது"
            else -> arguments["setting"].orEmpty()
        }
        return ConfirmationRequest(tool = name, message = "$label ${if (on == true) "ஆன்" else "ஆஃப்"} பண்ணட்டுமா?", confirmLabel = "சரி")
    }

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        val setting = arguments["setting"].orEmpty().trim().lowercase()
        val on = parseOnOff(arguments["value"].orEmpty()) ?: return ToolResult.Error("ஆன் பண்ணணுமா, ஆஃப் பண்ணணுமா?")
        if (setting !in ToolSpecs.VOICE_SETTINGS) return ToolResult.Error("இதை voice-ல மாத்த முடியாது.")
        if (!arguments.isConfirmed()) return ToolResult.RequiresConfirmation(confirmationFor(arguments).message)
        when (setting) {
            "wake_word" -> prefs.wakeWordEnabled = on
            "mute" -> prefs.muted = on
            "demo_mode" -> prefs.demoMode = on
            "speak_replies" -> prefs.speakReplies = on
        }
        onChanged()
        if (setting == "mute" && on) return ToolResult.Success("சரி, mute பண்றேன். மறுபடி பேச திரையில mic பொத்தானை அழுத்துங்க.")
        return ToolResult.Success("சரி, ${if (on) "ஆன்" else "ஆஃப்"} பண்ணிட்டேன்.")
    }

    companion object {
        fun parseOnOff(value: String): Boolean? = when (value.trim().lowercase()) {
            "on", "true", "yes", "enable", "enabled", "ஆன்", "aan", "start" -> true
            "off", "false", "no", "disable", "disabled", "ஆஃப்", "aaf", "stop" -> false
            else -> null
        }
    }
}

/** "இனிமே ‘அம்மா’ன்னு கூப்பிட்டா கேளு" → Kural answers to that name from now on, after the user confirms. */
class SetWakeWordTool(private val prefs: PreferencesStore, private val onChanged: () -> Unit) : PhoneTool {
    override val name = ToolSpecs.SET_WAKE_WORD

    private fun clean(arguments: Map<String, String>) =
        arguments["word"].orEmpty().trim().trim('\'', '"', '‘', '’', '“', '”', '.', ',')

    override fun precheck(arguments: Map<String, String>): String? {
        val word = clean(arguments)
        return when {
            word.length < 2 -> "பெயர் சரியா கேட்கல. மறுபடி சொல்லுங்க."
            word.length > 24 || word.split(' ').size > 3 -> "சின்ன பெயரா சொல்லுங்க, ஒன்னு ரெண்டு வார்த்தை."
            else -> null
        }
    }

    override fun confirmationFor(arguments: Map<String, String>) = ConfirmationRequest(
        tool = name,
        message = "இனிமே ‘${clean(arguments)}’ன்னு கூப்பிட்டா கேட்பேன். சரியா?",
        confirmLabel = "சரி",
    )

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        precheck(arguments)?.let { return ToolResult.Error(it) }
        if (!arguments.isConfirmed()) return ToolResult.RequiresConfirmation(confirmationFor(arguments).message)
        prefs.wakeWord = clean(arguments)
        prefs.wakeWordEnabled = true
        onChanged()
        return ToolResult.Success("சரி. இனிமே ‘${prefs.wakeWord}’ன்னு கூப்பிடுங்க.")
    }
}
