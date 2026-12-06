package com.hedremo.jarvisremote.social

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.hedremo.jarvisremote.notifications.MessagingApp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AndroidSocialDirectoryInstrumentedTest {
    @Test
    fun handlesAreSavedAndConflictingNamesRemainAmbiguous() = runBlocking {
        isolated { context ->
            val directory = SocialDirectory(context)
            assertEquals(2, directory.save(MessagingApp.INSTAGRAM, listOf(
                SocialContact("Test Name", "test.a"), SocialContact("Test Name", "test.b"),
            )))
            assertEquals("test.b", directory.resolve(MessagingApp.INSTAGRAM, "@test.b"))
            assertTrue(runCatching { directory.resolve(MessagingApp.INSTAGRAM, "Test Name") }.isFailure)
        }
    }

    @Test
    fun hiddenWhatsAppImporterSavesNamesFromTheContactPicker() = runBlocking {
        isolated { context ->
            withContext(Dispatchers.Main) {
                val browser = AndroidSocialBrowser.create(context, MessagingApp.WHATSAPP)
                try {
                    browser.loadDataWithBaseURL("https://web.whatsapp.com/", """
                        <!doctype html><meta charset="utf-8">
                        <div id="pane-side"><button title="New chat">New chat</button></div>
                        <div data-testid="drawer-left">
                          <div role="listitem"><span title="Fixture A">Fixture A</span></div>
                          <div role="listitem"><span title="Fixture B">Fixture B</span></div>
                        </div>
                    """.trimIndent(), "text/html", "utf-8", null)
                    val count = AndroidSocialBrowser.importContacts(context, MessagingApp.WHATSAPP, browser)
                    assertEquals(2, count)
                    assertEquals(listOf("Fixture A", "Fixture B"),
                        SocialDirectory(context).contacts(MessagingApp.WHATSAPP).map(SocialContact::name))
                } finally {
                    AndroidSocialBrowser.destroy(browser)
                }
            }
        }
    }

    private suspend fun isolated(test: suspend (Context) -> Unit) {
        val base = InstrumentationRegistry.getInstrumentation().targetContext
        val name = "social_directory_test_${System.nanoTime()}"
        val context = object : ContextWrapper(base) {
            override fun getApplicationContext(): Context = this
            override fun getSharedPreferences(key: String, mode: Int): SharedPreferences =
                base.getSharedPreferences(name, mode)
        }
        try {
            test(context)
        } finally {
            base.deleteSharedPreferences(name)
        }
    }
}
