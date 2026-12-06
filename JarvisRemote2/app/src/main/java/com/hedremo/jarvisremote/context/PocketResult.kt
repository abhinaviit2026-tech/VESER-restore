package com.hedremo.jarvisremote.context

/** A small, voice-friendly result type for pocket-assistant platform integrations. */
sealed interface PocketResult<out T> {
    val message: String

    data class Success<T>(
        val value: T,
        override val message: String,
    ) : PocketResult<T>

    data class Unavailable(
        override val message: String,
    ) : PocketResult<Nothing>

    data class PermissionRequired(
        val permission: String,
        override val message: String,
    ) : PocketResult<Nothing>

    data class Failure(
        override val message: String,
    ) : PocketResult<Nothing>
}
