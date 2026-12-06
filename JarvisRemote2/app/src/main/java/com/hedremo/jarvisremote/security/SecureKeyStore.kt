package com.hedremo.jarvisremote.security

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withContext
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

private val Context.secureDataStore: DataStore<Preferences> by preferencesDataStore(name = "secure_prefs")

/**
 * Encrypts the Gemini API key with an AES-256-GCM key held in the Android Keystore
 * (never extractable), persisting only {iv, ciphertext} as Base64 in a dedicated DataStore.
 * The key is never hardcoded, never logged, never in BuildConfig.
 */
class SecureKeyStore(private val context: Context) {

    companion object {
        private const val KEYSTORE = "AndroidKeyStore"
        private const val KEY_ALIAS = "vesper_api_key_aes"
        private const val GCM_TAG_BITS = 128
        private val PREF_IV = stringPreferencesKey("api_key_iv")
        private val PREF_CIPHER = stringPreferencesKey("api_key_cipher")
        // Secondary secret (YouTube Data API key).
        private val PREF_YT_IV = stringPreferencesKey("yt_key_iv")
        private val PREF_YT_CIPHER = stringPreferencesKey("yt_key_cipher")
        // Google Maps Platform key used by Places Nearby Search.
        private val PREF_MAPS_IV = stringPreferencesKey("maps_key_iv")
        private val PREF_MAPS_CIPHER = stringPreferencesKey("maps_key_cipher")
    }

    private fun getOrCreateSecretKey(): SecretKey {
        val ks = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (ks.getEntry(KEY_ALIAS, null) as? KeyStore.SecretKeyEntry)?.let { return it.secretKey }

        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE)
        val spec = KeyGenParameterSpec.Builder(
            KEY_ALIAS,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
        )
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            // No setUserAuthenticationRequired: the key must be usable by the background
            // voice service. Action-level protection is handled separately by the biometric gate.
            .build()
        generator.init(spec)
        return generator.generateKey()
    }

    suspend fun saveApiKey(apiKey: String) = withContext(Dispatchers.IO) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateSecretKey())
        val iv = cipher.iv
        val cipherText = cipher.doFinal(apiKey.toByteArray(Charsets.UTF_8))
        context.secureDataStore.edit { prefs ->
            prefs[PREF_IV] = Base64.encodeToString(iv, Base64.NO_WRAP)
            prefs[PREF_CIPHER] = Base64.encodeToString(cipherText, Base64.NO_WRAP)
        }
    }

    suspend fun getApiKey(): String? = withContext(Dispatchers.IO) {
        val prefs = context.secureDataStore.data.first()
        val ivB64 = prefs[PREF_IV] ?: return@withContext null
        val cipherB64 = prefs[PREF_CIPHER] ?: return@withContext null
        try {
            val iv = Base64.decode(ivB64, Base64.NO_WRAP)
            val cipherText = Base64.decode(cipherB64, Base64.NO_WRAP)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateSecretKey(), GCMParameterSpec(GCM_TAG_BITS, iv))
            String(cipher.doFinal(cipherText), Charsets.UTF_8)
        } catch (e: Exception) {
            null
        }
    }

    suspend fun hasApiKey(): Boolean = getApiKey() != null

    suspend fun clearApiKey() = withContext(Dispatchers.IO) {
        context.secureDataStore.edit { prefs ->
            prefs.remove(PREF_IV)
            prefs.remove(PREF_CIPHER)
        }
    }

    // ── YouTube Data API key (same AES key, separate ciphertext) ────────────────

    suspend fun saveYouTubeKey(apiKey: String) = withContext(Dispatchers.IO) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateSecretKey())
        val cipherText = cipher.doFinal(apiKey.toByteArray(Charsets.UTF_8))
        context.secureDataStore.edit { prefs ->
            prefs[PREF_YT_IV] = Base64.encodeToString(cipher.iv, Base64.NO_WRAP)
            prefs[PREF_YT_CIPHER] = Base64.encodeToString(cipherText, Base64.NO_WRAP)
        }
    }

    suspend fun getYouTubeKey(): String? = withContext(Dispatchers.IO) {
        val prefs = context.secureDataStore.data.first()
        val ivB64 = prefs[PREF_YT_IV] ?: return@withContext null
        val cipherB64 = prefs[PREF_YT_CIPHER] ?: return@withContext null
        try {
            val iv = Base64.decode(ivB64, Base64.NO_WRAP)
            val cipherText = Base64.decode(cipherB64, Base64.NO_WRAP)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateSecretKey(), GCMParameterSpec(GCM_TAG_BITS, iv))
            String(cipher.doFinal(cipherText), Charsets.UTF_8)
        } catch (e: Exception) { null }
    }

    suspend fun saveMapsKey(apiKey: String) = withContext(Dispatchers.IO) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateSecretKey())
        val cipherText = cipher.doFinal(apiKey.toByteArray(Charsets.UTF_8))
        context.secureDataStore.edit { prefs ->
            prefs[PREF_MAPS_IV] = Base64.encodeToString(cipher.iv, Base64.NO_WRAP)
            prefs[PREF_MAPS_CIPHER] = Base64.encodeToString(cipherText, Base64.NO_WRAP)
        }
    }

    suspend fun getMapsKey(): String? = withContext(Dispatchers.IO) {
        val prefs = context.secureDataStore.data.first()
        val ivB64 = prefs[PREF_MAPS_IV] ?: return@withContext null
        val cipherB64 = prefs[PREF_MAPS_CIPHER] ?: return@withContext null
        try {
            val iv = Base64.decode(ivB64, Base64.NO_WRAP)
            val cipherText = Base64.decode(cipherB64, Base64.NO_WRAP)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateSecretKey(), GCMParameterSpec(GCM_TAG_BITS, iv))
            String(cipher.doFinal(cipherText), Charsets.UTF_8)
        } catch (e: Exception) { null }
    }

    suspend fun hasMapsKey(): Boolean = getMapsKey() != null

    suspend fun clearMapsKey() = withContext(Dispatchers.IO) {
        context.secureDataStore.edit { prefs ->
            prefs.remove(PREF_MAPS_IV)
            prefs.remove(PREF_MAPS_CIPHER)
        }
    }
}
