package com.hedremo.jarvisremote.phone

import android.app.KeyguardManager
import android.app.Instrumentation
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AppLaunchInstrumentedTest {
    @Test
    fun lockGateMatchesCredentialLock() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        assertEquals(context.getSystemService(KeyguardManager::class.java).isDeviceLocked,
            LockGuard(context).isDeviceLocked())
    }

    @Test
    fun openAndReopenExistingWhatsAppAndInstagramTasks() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        for ((requested, target) in listOf("whatsapp" to "com.whatsapp", "insta" to "com.instagram.android")) {
            val firstTask = launchAndCheck(instrumentation, requested, target)
            val existingTask = launchAndCheck(instrumentation, requested, target)
            assertEquals(firstTask, existingTask)
        }
        bringVesperToFront(instrumentation)
    }

    private fun launchAndCheck(instrumentation: Instrumentation, requested: String, target: String): String {
        bringVesperToFront(instrumentation)
        val context = instrumentation.targetContext
        var result: PhoneActionExecutor.Result? = null
        instrumentation.runOnMainSync {
            result = PhoneActionExecutor(context).openApp(requested)
        }
        assertTrue(result is PhoneActionExecutor.Result.Success)
        return waitForTopTask(instrumentation, target)
    }

    private fun bringVesperToFront(instrumentation: Instrumentation) {
        val pkg = instrumentation.targetContext.packageName
        shell(instrumentation, "am start -n $pkg/.MainActivity")
        waitForTopTask(instrumentation, pkg)
    }

    private fun waitForTopTask(instrumentation: Instrumentation, target: String): String {
        val pattern = Regex("topResumedActivity=.*\\s" + Regex.escape(target) + "/[^\\s]+ t([0-9]+)")
        repeat(20) {
            val text = shell(instrumentation, "dumpsys activity activities")
            pattern.find(text)?.let { return it.groupValues[1] }
            SystemClock.sleep(200)
        }
        throw AssertionError("$target did not become the foreground task")
    }

    private fun shell(instrumentation: Instrumentation, command: String): String =
        android.os.ParcelFileDescriptor.AutoCloseInputStream(
            instrumentation.uiAutomation.executeShellCommand(command)
        ).bufferedReader().use { it.readText() }
}
