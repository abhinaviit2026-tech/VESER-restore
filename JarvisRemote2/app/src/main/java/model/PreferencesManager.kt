package com.hedremo.jarvisremote.model

import android.content.Context
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.*
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.map
import java.io.IOException

private val Context.dataStore: DataStore<Preferences> by preferencesDataStore(name = "jarvis_prefs")

/**
 * PreferencesManager
 * Saves/restores connection settings across app launches using DataStore.
 */
class PreferencesManager(context: Context) {

    private val dataStore = context.dataStore

    companion object {
        val KEY_ADDRESS     = stringPreferencesKey("server_address")
        val KEY_MODE        = stringPreferencesKey("connection_mode")
        val KEY_REMOTE_URL  = stringPreferencesKey("remote_url")
        val KEY_AUTO_CONN   = booleanPreferencesKey("auto_connect")
        val KEY_AUTH_TOKEN  = stringPreferencesKey("auth_token")
    }

    val configFlow: Flow<ConnectionConfig> = dataStore.data
        .catch { e ->
            if (e is IOException) emit(emptyPreferences())
            else throw e
        }
        .map { prefs ->
            ConnectionConfig(
                address     = prefs[KEY_ADDRESS]    ?: "192.168.1.100:5000",
                mode        = if (prefs[KEY_MODE] == "REMOTE") ConnectionConfig.Mode.REMOTE
                else ConnectionConfig.Mode.WIFI,
                remoteUrl   = prefs[KEY_REMOTE_URL] ?: "",
                autoConnect = prefs[KEY_AUTO_CONN]  ?: false,
                authToken   = prefs[KEY_AUTH_TOKEN] ?: ""
            )
        }

    suspend fun save(config: ConnectionConfig) {
        dataStore.edit { prefs ->
            prefs[KEY_ADDRESS]    = config.address
            prefs[KEY_MODE]       = config.mode.name
            prefs[KEY_REMOTE_URL] = config.remoteUrl
            prefs[KEY_AUTO_CONN]  = config.autoConnect
            prefs[KEY_AUTH_TOKEN] = config.authToken
        }
    }

    suspend fun saveAddress(address: String) {
        dataStore.edit { it[KEY_ADDRESS] = address }
    }

    suspend fun saveMode(mode: ConnectionConfig.Mode) {
        dataStore.edit { it[KEY_MODE] = mode.name }
    }

    suspend fun saveAuthToken(token: String) = saveToken(token)

    suspend fun saveToken(token: String) {
        dataStore.edit { it[KEY_AUTH_TOKEN] = token }
    }
}
