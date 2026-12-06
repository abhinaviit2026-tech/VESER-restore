package com.hedremo.jarvisremote.social

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.WebView
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import com.hedremo.jarvisremote.notifications.MessagingApp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

class SocialLoginActivity : ComponentActivity() {
    private var browser: WebView? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = intent.getStringExtra(EXTRA_APP)?.let { runCatching { MessagingApp.valueOf(it) }.getOrNull() }
            ?.takeIf { it == MessagingApp.WHATSAPP || it == MessagingApp.INSTAGRAM }
            ?: return finish()

        val status = TextView(this).apply {
            text = "Sign in to ${app.displayName} here. Contacts sync after the account is linked."
            setPadding(20, 12, 20, 12)
        }
        val done = Button(this).apply {
            text = "Back to Settings"
            setOnClickListener { finish() }
        }
        val view = AndroidSocialBrowser.create(this, app) {
            browser = null
            status.text = "Android stopped the browser. Return to Settings and reopen login."
        }
        browser = view
        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(status)
            addView(view, LinearLayout.LayoutParams(-1, 0, 1f))
            addView(done, LinearLayout.LayoutParams(-1, -2))
        })
        view.loadUrl(AndroidSocialBrowser.address(app))
        lifecycleScope.launch {
            while (browser === view && !AndroidSocialBrowser.linked(view, app)) delay(1100)
            if (browser !== view) return@launch
            status.text = "Linked on Android. Saving contacts…"
            try {
                val count = AndroidSocialBrowser.importContacts(this@SocialLoginActivity, app, view)
                status.text = "Saved $count ${app.displayName} contacts on this device."
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                status.text = error.message ?: "Could not import contacts."
            }
        }
    }

    override fun onDestroy() {
        if (browser != null) CookieManager.getInstance().flush()
        browser?.let(AndroidSocialBrowser::destroy)
        browser = null
        super.onDestroy()
    }

    companion object {
        private const val EXTRA_APP = "app"
        internal fun intent(context: Context, app: MessagingApp) =
            Intent(context, SocialLoginActivity::class.java).putExtra(EXTRA_APP, app.name)
    }
}
