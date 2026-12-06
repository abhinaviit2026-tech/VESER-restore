package com.hedremo.jarvisremote.context

import android.app.Notification
import android.content.Context
import android.service.notification.StatusBarNotification
import androidx.core.app.NotificationManagerCompat

data class CapturedNotificationText(
    val packageName: String,
    val postedAtMillis: Long,
    val lines: List<String>,
    val isOngoing: Boolean = false,
)

enum class MapsRouteState {
    ACTIVE_GUIDANCE,
    REROUTING,
    ARRIVED,
}

data class GoogleMapsNavigationStatus(
    val instruction: String,
    val distanceText: String?,
    val etaText: String?,
    val destination: String?,
    val observedAtMillis: Long,
    val sourceLines: List<String>,
    val routeState: MapsRouteState = MapsRouteState.ACTIVE_GUIDANCE,
)

/** Parses the latest turn instruction that Google Maps exposes in its navigation notification. */
object GoogleMapsNavigationStatusReader {

    const val GOOGLE_MAPS_PACKAGE = "com.google.android.apps.maps"

    fun isNotificationAccessEnabled(context: Context): Boolean =
        NotificationManagerCompat.getEnabledListenerPackages(context)
            .contains(context.packageName)

    fun read(activeNotifications: Array<StatusBarNotification>): PocketResult<GoogleMapsNavigationStatus> {
        val status = activeNotifications.asSequence()
            .filter { it.packageName == GOOGLE_MAPS_PACKAGE }
            .sortedByDescending { it.postTime }
            .map(::capture)
            .mapNotNull(::parse)
            .firstOrNull()
            ?: return PocketResult.Unavailable(
                "Google Maps isn't exposing an active navigation notification. " +
                    "Start navigation and make sure Vesper has Notification Access."
            )

        return PocketResult.Success(status, status.toSpokenText())
    }

    /** Pure entry point for notification text already captured by a listener or a test. */
    fun readCaptured(notifications: List<CapturedNotificationText>): PocketResult<GoogleMapsNavigationStatus> {
        val status = notifications.asSequence()
            .filter { it.packageName == GOOGLE_MAPS_PACKAGE }
            .sortedByDescending { it.postedAtMillis }
            .mapNotNull(::parse)
            .firstOrNull()
            ?: return PocketResult.Unavailable(
                "I couldn't find an active Google Maps direction in the captured notifications."
            )
        return PocketResult.Success(status, status.toSpokenText())
    }

    fun capture(notification: StatusBarNotification): CapturedNotificationText {
        val extras = notification.notification.extras
        val lines = buildList {
            addExtra(extras.getCharSequence(Notification.EXTRA_TITLE))
            addExtra(extras.getCharSequence(Notification.EXTRA_TEXT))
            addExtra(extras.getCharSequence(Notification.EXTRA_BIG_TEXT))
            addExtra(extras.getCharSequence(Notification.EXTRA_SUB_TEXT))
            addExtra(extras.getCharSequence(Notification.EXTRA_SUMMARY_TEXT))
            addExtra(extras.getCharSequence(Notification.EXTRA_INFO_TEXT))
            extras.getCharSequenceArray(Notification.EXTRA_TEXT_LINES)?.forEach { addExtra(it) }
        }.normalizeLines()
        return CapturedNotificationText(
            packageName = notification.packageName,
            postedAtMillis = notification.postTime,
            lines = lines,
            isOngoing = notification.notification.flags and Notification.FLAG_ONGOING_EVENT != 0,
        )
    }

    fun parse(notification: CapturedNotificationText): GoogleMapsNavigationStatus? {
        if (notification.packageName != GOOGLE_MAPS_PACKAGE) return null
        val lines = notification.lines.normalizeLines()
        if (lines.isEmpty()) return null

        val distance = lines.firstNotNullOfOrNull { DISTANCE_REGEX.find(it)?.value }
        val eta = lines.firstNotNullOfOrNull { ETA_REGEX.find(it)?.value }
        val instruction = lines.firstOrNull(::looksLikeTurnInstruction)
            ?: lines.firstOrNull { line ->
                !isMapsLabel(line) && !isOnlyTripMetrics(line)
            }

        // Ongoing Maps notifications with trip metrics are navigation even when localized text does
        // not match the English turn keywords. Non-ongoing generic Maps alerts are rejected.
        val likelyNavigation = instruction?.let(::looksLikeTurnInstruction) == true ||
            (notification.isOngoing && (distance != null || eta != null))
        if (!likelyNavigation) return null

        val usefulInstruction = instruction
            ?: lines.firstOrNull { !isMapsLabel(it) }
            ?: return null
        val destination = lines.firstNotNullOfOrNull { line ->
            DESTINATION_REGEX.find(line)?.groupValues?.getOrNull(1)?.trim()?.takeIf { it.isNotEmpty() }
        }
        val allText = lines.joinToString(" ").lowercase()
        val routeState = when {
            REROUTING_KEYWORDS.any(allText::contains) -> MapsRouteState.REROUTING
            ARRIVAL_KEYWORDS.any(allText::contains) -> MapsRouteState.ARRIVED
            else -> MapsRouteState.ACTIVE_GUIDANCE
        }
        return GoogleMapsNavigationStatus(
            instruction = usefulInstruction,
            distanceText = distance,
            etaText = eta,
            destination = destination,
            observedAtMillis = notification.postedAtMillis,
            sourceLines = lines,
            routeState = routeState,
        )
    }

    fun GoogleMapsNavigationStatus.toSpokenText(): String = buildString {
        when (routeState) {
            MapsRouteState.REROUTING ->
                append("Google Maps is recalculating, so you may be off route. Next direction: ")
            MapsRouteState.ARRIVED -> append("Google Maps says you have arrived. Status: ")
            MapsRouteState.ACTIVE_GUIDANCE -> append("Current Google Maps direction: ")
        }
        append(instruction.trim().trimEnd('.', ' '))
        append('.')
        val metrics = listOfNotNull(
            distanceText?.let { "$it remaining" },
            etaText?.let { "$it estimated" },
        ).distinct()
        if (metrics.isNotEmpty()) {
            append(' ')
            append(metrics.joinToString(", "))
            append('.')
        }
        if (routeState == MapsRouteState.ACTIVE_GUIDANCE) {
            append(" Maps has not reported rerouting.")
        }
    }

    private fun MutableList<String>.addExtra(value: CharSequence?) {
        value?.toString()?.let(::add)
    }

    private fun List<String>.normalizeLines(): List<String> = asSequence()
        .flatMap { it.lineSequence() }
        .map { it.replace(WHITESPACE_REGEX, " ").trim() }
        .filter { it.isNotEmpty() }
        .distinctBy { it.lowercase() }
        .toList()

    private fun looksLikeTurnInstruction(line: String): Boolean {
        val normalized = line.lowercase()
        return TURN_KEYWORDS.any { keyword ->
            normalized == keyword || normalized.startsWith("$keyword ") ||
                normalized.contains(" $keyword ")
        }
    }

    private fun isMapsLabel(line: String): Boolean {
        val normalized = line.trim().lowercase()
        return normalized == "google maps" || normalized == "maps" || normalized == "navigation"
    }

    private fun isOnlyTripMetrics(line: String): Boolean {
        var remainder = line
        remainder = DISTANCE_REGEX.replace(remainder, "")
        remainder = ETA_REGEX.replace(remainder, "")
        remainder = remainder.replace(Regex("[()|,.;:\\-\\u2022\\u00b7\\s]"), "")
        return remainder.isEmpty()
    }

    private val TURN_KEYWORDS = setOf(
        "turn", "continue", "head", "keep", "merge", "take", "exit", "enter",
        "at the roundabout", "make a u-turn", "u-turn", "proceed", "rerouting",
        "recalculating", "you have arrived", "destination is", "then",
    )
    private val REROUTING_KEYWORDS = setOf("rerouting", "recalculating", "finding another route")
    private val ARRIVAL_KEYWORDS = setOf("you have arrived", "arrived at your destination", "destination reached")
    private val DISTANCE_REGEX = Regex(
        "(?i)\\b\\d+(?:[.,]\\d+)?\\s*(?:km|kilomet(?:er|re)s?|m|met(?:er|re)s?|mi|miles?|ft|feet)\\b"
    )
    private val ETA_REGEX = Regex(
        "(?i)\\b(?:\\d+\\s*(?:h|hr|hrs|hour|hours)(?:\\s*\\d+\\s*(?:min|mins|minutes?))?|" +
            "\\d+\\s*(?:min|mins|minutes?))\\b"
    )
    private val DESTINATION_REGEX = Regex(
        "(?i)(?:navigating to|directions to|destination(?: is)?[: ]+)\\s*(.+)$"
    )
    private val WHITESPACE_REGEX = Regex("\\s+")
}
