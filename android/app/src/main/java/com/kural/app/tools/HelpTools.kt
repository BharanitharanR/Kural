package com.kural.app.tools

import com.kural.app.contacts.ContactResolver
import com.kural.app.network.CallPersonRequest
import com.kural.app.network.HelpRequest
import com.kural.app.network.MissionException
import com.kural.app.network.MissionService
import com.kural.app.network.MissionStatus
import com.kural.app.planner.ToolSpecs
import com.kural.app.storage.PreferencesStore

/** Called when the backend accepted a mission, so the app can follow it. [title] is shown on the card. */
typealias MissionStarted = (status: MissionStatus, title: String) -> Unit

private const val SERVER_DOWN = "Server-ஐ அணுக முடியல. கொஞ்ச நேரம் கழிச்சு மறுபடி சொல்லுங்க."

/** "என் வீடு Anna Nagar 2nd street, Chennai" → saved on the tablet after the user confirms the read-back. */
class SetHomeAddressTool(private val prefs: PreferencesStore) : PhoneTool {
    override val name = ToolSpecs.SET_HOME_ADDRESS

    override fun precheck(arguments: Map<String, String>): String? =
        if (arguments["address"].orEmpty().trim().length < 5) "முகவரி சரியா கேட்கல. தெரு, ஏரியா, ஊர் சொல்லுங்க." else null

    override fun confirmationFor(arguments: Map<String, String>) = ConfirmationRequest(
        tool = name,
        message = "உங்க வீட்டு முகவரி: ${arguments["address"].orEmpty().trim()}. சேமிக்கட்டுமா?",
        confirmLabel = "சேமி",
    )

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        val address = arguments["address"].orEmpty().trim()
        precheck(arguments)?.let { return ToolResult.Error(it) }
        if (!arguments.isConfirmed()) return ToolResult.RequiresConfirmation(confirmationFor(arguments).message)
        prefs.homeAddress = address.take(300)
        return ToolResult.Success("வீட்டு முகவரியை சேமிச்சுட்டேன். உதவி தேவைப்பட்டா அங்க அனுப்புவேன்.")
    }
}

/**
 * "Pipe odanjiduchu" / "current illa": the backend finds the nearest electrician/plumber/mechanic, calls them one by one,
 * messages them on WhatsApp if nobody answers, and reports back. The home address leaves the tablet only here,
 * and only after the user said yes.
 */
class RequestHelpTool(
    private val homeAddress: () -> String?,
    private val missions: () -> MissionService,
    private val locale: () -> String,
    private val sessionId: () -> String? = { null },
    private val onStarted: MissionStarted,
) : PhoneTool {
    override val name = ToolSpecs.REQUEST_HELP

    override fun precheck(arguments: Map<String, String>): String? =
        if (homeAddress() == null) "முதல்ல உங்க வீட்டு முகவரியை சொல்லுங்க. உதாரணம்: \"என் வீடு Anna Nagar 2nd street, Chennai\"." else null

    override fun confirmationFor(arguments: Map<String, String>): ConfirmationRequest {
        val who = label(category(arguments))
        return ConfirmationRequest(
            tool = name,
            message = "வீட்டுக்கு பக்கத்துல ஒரு $who-ஐ தேடி call பண்ணட்டுமா? (${arguments["problem"].orEmpty().trim()})",
            confirmLabel = "கூப்பிடு",
        )
    }

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        val address = homeAddress() ?: return ToolResult.Error(precheck(arguments)!!)
        if (!arguments.isConfirmed()) return ToolResult.RequiresConfirmation(confirmationFor(arguments).message)
        val category = category(arguments)
        val status = try {
            missions().startHelp(HelpRequest(arguments["problem"].orEmpty().trim(), category, address, locale(), sessionId()))
        } catch (e: MissionException) {
            return ToolResult.Error(SERVER_DOWN)
        }
        onStarted(status, "${label(category)} தேடல்")
        return ToolResult.Success("சரி, ${label(category)}-ஐ தேடி call பண்றேன். என்ன ஆச்சுன்னு சொல்லிட்டே இருப்பேன்.")
    }

    companion object {
        fun category(arguments: Map<String, String>): String =
            arguments["category"].orEmpty().trim().lowercase().takeIf { it in ToolSpecs.HELP_CATEGORIES } ?: "other"

        fun label(category: String) = when (category) {
            "electrician" -> "எலக்ட்ரீஷியன்"
            "plumber" -> "பிளம்பர்"
            "mechanic" -> "மெக்கானிக்"
            else -> "உதவிக்கு ஆள்"
        }
    }
}

/**
 * "En paiyanukku call pannu, tyre puncture": the backend phones the family member, works out where they are
 * from what they describe, and finds help near them. Their number leaves the tablet only for this confirmed call.
 */
class CallContactTool(
    private val contacts: ContactResolver,
    private val demoMode: () -> Boolean,
    private val missions: () -> MissionService,
    private val locale: () -> String,
    private val sessionId: () -> String? = { null },
    private val onStarted: MissionStarted,
) : PhoneTool {
    override val name = ToolSpecs.CALL_CONTACT

    override fun precheck(arguments: Map<String, String>): String? {
        if (demoMode()) return "Demo mode-ல யாருக்கும் call பண்ண மாட்டேன். Demo mode-ஐ ஆஃப் பண்ணுங்க."
        val person = contacts.resolve(arguments["recipient"].orEmpty()) ?: return "யாருக்கு call பண்ணணும்னு புரியல."
        if (person.phone == null) {
            return "உங்க ${person.relationship.tamilLabel} நம்பர் இன்னும் சேர்க்கல. " +
                "\"என் ${person.relationship.tamilLabel} நம்பர் …\" னு சொல்லுங்க."
        }
        return null
    }

    override fun confirmationFor(arguments: Map<String, String>): ConfirmationRequest {
        val person = contacts.resolve(arguments["recipient"].orEmpty())
        val who = person?.let { "உங்க ${it.relationship.tamilLabel} ${it.name}" } ?: "இவர்"
        return ConfirmationRequest(
            tool = name,
            message = "$who-க்கு Kural call பண்ணட்டுமா? (${arguments["purpose"].orEmpty().trim()})",
            recipientName = person?.name,
            confirmLabel = "கூப்பிடு",
        )
    }

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        precheck(arguments)?.let { return ToolResult.Error(it) }
        val person = contacts.resolve(arguments["recipient"].orEmpty())!!
        if (!arguments.isConfirmed()) return ToolResult.RequiresConfirmation(confirmationFor(arguments).message)
        val status = try {
            missions().callPerson(
                CallPersonRequest(
                    relationship = person.relationship.id,
                    name = person.name,
                    phone = person.phone!!,
                    goal = arguments["purpose"].orEmpty().trim(),
                    locale = locale(),
                    sessionId = sessionId(),
                ),
            )
        } catch (e: MissionException) {
            return ToolResult.Error(SERVER_DOWN)
        }
        onStarted(status, "${person.name}-க்கு call")
        return ToolResult.Success("சரி, ${person.name}-க்கு call பண்றேன். என்ன ஆச்சுன்னு சொல்றேன்.")
    }
}

/** "Rendavadhu" / "Ramesh" / "neengale paathukonga" while the server waits for a pick from its shortlist. */
class ChooseProviderTool(
    private val awaitingChoice: () -> Boolean,
    private val choose: suspend (String) -> Boolean,
) : PhoneTool {
    override val name = ToolSpecs.CHOOSE_PROVIDER

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        if (!awaitingChoice()) return ToolResult.Error("இப்போ தேர்ந்தெடுக்க எதுவும் இல்ல.")
        val choice = arguments["choice"].orEmpty().trim()
        return if (choose(choice)) {
            ToolResult.Success("சரி, அவங்களை கூப்பிடறேன்.")
        } else {
            ToolResult.Error("புரியல. ஒன்னு, ரெண்டு, மூணு, அல்லது \"நீங்களே\" சொல்லுங்க.")
        }
    }
}
