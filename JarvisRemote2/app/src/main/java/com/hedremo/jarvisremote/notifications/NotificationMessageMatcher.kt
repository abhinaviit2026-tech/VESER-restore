package com.hedremo.jarvisremote.notifications

/** Pure matching logic kept separate so voice-target selection can be unit tested. */
object NotificationMessageMatcher {

    data class Selection(
        val selected: InboxMessage? = null,
        val ambiguous: List<InboxMessage> = emptyList(),
        val matchedGroupAuthorOnly: Boolean = false
    )

    fun select(
        messages: List<InboxMessage>,
        senderQuery: String,
        appQuery: String? = null
    ): Selection {
        val appMatches = messages.filter { it.app.matches(appQuery) }
        if (appMatches.isEmpty()) return Selection()

        val normalizedQuery = normalizeForMatch(senderQuery)
        if (normalizedQuery.isBlank()) {
            val newestByTarget = newestPerTarget(appMatches)
            return if (newestByTarget.size == 1) Selection(selected = newestByTarget.first())
            else Selection(ambiguous = newestByTarget.take(MAX_AMBIGUOUS_CANDIDATES))
        }

        val ranked = appMatches.mapNotNull { message ->
            val targetScore = score(message.replyTarget, normalizedQuery)
            val authorScore = score(message.sender, normalizedQuery)
            val best = maxOf(targetScore, authorScore)
            if (best == 0) null else Ranked(
                message = message,
                score = best,
                authorOnly = message.isGroupConversation && authorScore > targetScore
            )
        }
        if (ranked.isEmpty()) return Selection()

        val bestScore = ranked.maxOf { it.score }
        val best = ranked.filter { it.score == bestScore }
        val newestByTarget = newestPerTarget(best.map { it.message })
        if (newestByTarget.size > 1) {
            return Selection(ambiguous = newestByTarget.take(MAX_AMBIGUOUS_CANDIDATES))
        }

        val selected = newestByTarget.first()
        val selectedRank = best.first { it.message.replyTarget == selected.replyTarget }
        return Selection(selected = selected, matchedGroupAuthorOnly = selectedRank.authorOnly)
    }

    fun isMatch(message: InboxMessage, senderQuery: String?, appQuery: String?): Boolean {
        if (!message.app.matches(appQuery)) return false
        val sender = normalizeForMatch(senderQuery.orEmpty())
        return sender.isBlank() || score(message.replyTarget, sender) > 0 || score(message.sender, sender) > 0
    }

    private fun newestPerTarget(messages: List<InboxMessage>): List<InboxMessage> = messages
        .groupBy { "${it.app.name}|${normalizeForMatch(it.replyTarget)}" }
        .values
        .mapNotNull { group -> group.maxByOrNull { it.receivedAtMs } }
        .sortedByDescending { it.receivedAtMs }

    private fun score(candidate: String, normalizedQuery: String): Int {
        val normalizedCandidate = normalizeForMatch(candidate)
        if (normalizedCandidate.isBlank()) return 0
        if (normalizedCandidate == normalizedQuery) return 100
        if (normalizedCandidate.startsWith("$normalizedQuery ")) return 90
        if (normalizedCandidate.contains(" $normalizedQuery ") ||
            normalizedCandidate.endsWith(" $normalizedQuery")) return 85
        if (normalizedCandidate.contains(normalizedQuery)) return 75

        val queryTokens = normalizedQuery.split(' ').filter { it.isNotBlank() }
        val candidateTokens = normalizedCandidate.split(' ').toSet()
        return if (queryTokens.isNotEmpty() && queryTokens.all { it in candidateTokens }) 65 else 0
    }

    private data class Ranked(
        val message: InboxMessage,
        val score: Int,
        val authorOnly: Boolean
    )

    private const val MAX_AMBIGUOUS_CANDIDATES = 4
}
