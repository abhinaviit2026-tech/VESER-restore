package com.hedremo.jarvisremote.notifications

import android.app.Notification
import android.app.PendingIntent
import android.app.Person
import android.app.RemoteInput
import android.content.BroadcastReceiver
import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import android.content.Intent
import android.content.IntentFilter
import android.os.SystemClock
import android.os.UserHandle
import android.service.notification.StatusBarNotification
import androidx.core.content.ContextCompat
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

@RunWith(AndroidJUnit4::class)
class PocketSocialInstrumentedTest {
    @Test
    fun whatsappNicknameAndDelayedAndroidReply() = runBlocking {
        val start = SystemClock.elapsedRealtime()
        exercise("com.whatsapp", MessagingApp.WHATSAPP)
        assertTrue(SystemClock.elapsedRealtime() - start >= 3_000)
    }

    @Test
    fun instagramCapturedMessageAndAndroidReply() = runBlocking {
        exercise("com.instagram.android", MessagingApp.INSTAGRAM)
    }

    private suspend fun exercise(packageName: String, app: MessagingApp) {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val prefix = "notification_fixture_${app.name}_${System.nanoTime()}_"
        val preferenceNames = mutableSetOf<String>()
        val fixture = object : ContextWrapper(context) {
            override fun getApplicationContext(): Context = this
            override fun getSharedPreferences(name: String, mode: Int): SharedPreferences {
                preferenceNames.add(prefix + name)
                return context.getSharedPreferences(prefix + name, mode)
            }
        }
        val inbox = NotificationInbox(fixture)
        val social = PocketSocial(fixture, inbox)
        val action = "${context.packageName}.POCKET_REPLY.${app.name}"
        val results = LinkedBlockingQueue<String>()
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) {
                RemoteInput.getResultsFromIntent(intent)?.getCharSequence("reply")
                    ?.toString()?.let(results::offer)
            }
        }
        ContextCompat.registerReceiver(context, receiver, IntentFilter(action), ContextCompat.RECEIVER_NOT_EXPORTED)
        try {
            val token = PendingIntent.getBroadcast(context, app.ordinal,
                Intent(action).setPackage(context.packageName), PendingIntent.FLAG_MUTABLE)
            val reply = Notification.Action.Builder(null, "Reply", token)
                .addRemoteInput(RemoteInput.Builder("reply").build())
                .setSemanticAction(Notification.Action.SEMANTIC_ACTION_REPLY).build()
            val sender = Person.Builder().setName("Fixture Contact ${app.name}").build()
            val time = System.currentTimeMillis()
            val notification = Notification.Builder(context, "pocket-fixture")
                .setStyle(Notification.MessagingStyle(Person.Builder().setName("Owner").build())
                    .addMessage("A fixture preview", time, sender))
                .addAction(reply).build()
            val posted = StatusBarNotification(packageName, packageName, app.ordinal, null, 0, 0, 0,
                notification, UserHandle.getUserHandleForUid(android.os.Process.myUid()), time)
            val captured = inbox.capture(posted).message
            assertTrue(captured?.canReply == true)
            social.saveNickname(app, sender.name.toString(), "fixture")
            assertTrue(social.history(app, "fixture").contains("A fixture preview"))
            assertEquals(ReplyStatus.SENT, social.reply(app, "fixture", "Fixture reply").status)
            assertEquals("Fixture reply", results.poll(3, TimeUnit.SECONDS))
        } finally {
            context.unregisterReceiver(receiver)
            preferenceNames.forEach(context::deleteSharedPreferences)
        }
    }
}
