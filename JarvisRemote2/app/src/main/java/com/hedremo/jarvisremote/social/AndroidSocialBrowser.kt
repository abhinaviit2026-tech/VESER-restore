package com.hedremo.jarvisremote.social

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.net.Uri
import android.view.View
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import com.hedremo.jarvisremote.notifications.MessagingApp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import kotlin.coroutines.resume

internal data class SocialContact(val name: String, val username: String = "")

internal class SocialDirectory(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("android_social_directory", Context.MODE_PRIVATE)

    fun contacts(app: MessagingApp): List<SocialContact> {
        val rows = runCatching { JSONArray(prefs.getString(app.name, "[]")) }.getOrElse { JSONArray() }
        return List(rows.length()) { index ->
            val row = rows.getJSONObject(index)
            SocialContact(row.getString("name"), row.optString("username"))
        }
    }

    fun save(app: MessagingApp, items: List<SocialContact>): Int = synchronized(lock) {
        val known = (contacts(app) + items).associateBy { it.username.ifBlank { it.name }.lowercase() }
        val rows = JSONArray()
        known.values.sortedBy { it.name.lowercase() }.forEach { contact ->
            rows.put(JSONObject().put("name", contact.name).put("username", contact.username))
        }
        prefs.edit().putString(app.name, rows.toString()).apply()
        known.size
    }

    fun resolve(app: MessagingApp, requested: String): String {
        val wanted = requested.trim().trimStart('@')
        val matches = contacts(app).filter {
            it.name.equals(wanted, true) || it.username.equals(wanted, true)
        }
        check(matches.size <= 1) { "More than one saved contact matches. Say the exact username." }
        val match = matches.singleOrNull() ?: return wanted
        return if (app == MessagingApp.INSTAGRAM) match.username else match.name
    }

    private companion object { val lock = Any() }
}

internal object AndroidSocialBrowser {
    private val operations = mapOf(MessagingApp.WHATSAPP to Mutex(), MessagingApp.INSTAGRAM to Mutex())
    private val username = Regex("[A-Za-z0-9._]{1,30}")
    private val ownProfile = """
        (() => {
            const accounts = links => links.map(a => {
                const match = a.pathname.match(/^\/([a-z0-9._]{1,30})\/$/i);
                return match ? match[1].toLowerCase() : '';
            }).filter(Boolean);
            const visible = e => e.getClientRects().length > 0;
            const links = [...document.querySelectorAll('a[href]')].filter(visible);
            const explicit = accounts(links.filter(a =>
                /^(profile|your profile picture)$/i.test(a.querySelector('img')?.alt || '')
                || a.querySelector('svg[aria-label="Profile"]') || a.innerText.trim() === 'Profile'));
            if (new Set(explicit).size === 1) return explicit[0];

            const inbox = links.find(a => a.pathname === '/direct/inbox/' || a.pathname === '/direct/inbox');
            for (let area=inbox?.parentElement, i=0; area && i<10; area=area.parentElement, i++) {
                const sidebar = [...area.querySelectorAll('a[href]')];
                if (sidebar.length < 4 || sidebar.length > 16) continue;
                const candidates = accounts(sidebar.filter(a => visible(a) &&
                    !a.innerText.trim() && /profile picture/i.test(a.querySelector('img')?.alt || '')));
                if (new Set(candidates).size === 1) return candidates[0];
            }
            return '';
        })()
    """.trimIndent()

    private val instagramNavigation = """
        location.hostname.endsWith('instagram.com') &&
        [...document.querySelectorAll('a[href]')].some(a =>
            (a.pathname === '/direct/inbox/' || a.pathname === '/direct/inbox') && a.getClientRects().length > 0)
    """.trimIndent()

    fun address(app: MessagingApp): String = when (app) {
        MessagingApp.WHATSAPP -> "https://web.whatsapp.com/"
        MessagingApp.INSTAGRAM -> "https://www.instagram.com/"
        else -> error("Unsupported web account")
    }

    private fun allowed(app: MessagingApp, uri: Uri): Boolean {
        if (uri.scheme != "https") return false
        return when (app) {
            MessagingApp.WHATSAPP -> uri.host == "web.whatsapp.com" || uri.host == "www.whatsapp.com"
            MessagingApp.INSTAGRAM -> uri.host in setOf("www.instagram.com", "instagram.com",
                "accountscenter.instagram.com", "www.facebook.com", "m.facebook.com")
            else -> false
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    fun create(context: Context, app: MessagingApp, rendererFailed: (WebView) -> Unit = {}): WebView =
        WebView(context).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            if (app == MessagingApp.WHATSAPP) {
                val chrome = Regex("Chrome/[0-9.]+").find(settings.userAgentString)?.value
                if (chrome != null) {
                    settings.userAgentString = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 " +
                        "(KHTML, like Gecko) $chrome Safari/537.36"
                }
                settings.useWideViewPort = true
                settings.loadWithOverviewMode = true
            }
            CookieManager.getInstance().setAcceptCookie(true)
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
                    request.isForMainFrame && !allowed(app, request.url)

                override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) {
                    if (!allowed(app, Uri.parse(url))) view.stopLoading()
                }

                override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                    rendererFailed(view)
                    destroy(view)
                    return true
                }
            }
        }

    fun destroy(view: WebView) {
        (view.parent as? ViewGroup)?.removeView(view)
        view.destroy()
    }

    suspend fun linked(view: WebView, app: MessagingApp): Boolean = when (app) {
        MessagingApp.WHATSAPP -> js(view, """
            location.host === 'web.whatsapp.com' &&
            !!document.querySelector('#pane-side,#side [contenteditable=true],[aria-label="New chat"],[title="New chat"],[data-icon="new-chat-outline"]')
        """.trimIndent()) == true
        MessagingApp.INSTAGRAM -> js(view, instagramNavigation) == true ||
            (js(view, ownProfile) as? String)?.matches(username) == true
        else -> false
    }

    suspend fun sync(context: Context, app: MessagingApp): Int =
        background(context, app) { view -> importContacts(context, app, view) }

    suspend fun importContacts(context: Context, app: MessagingApp, view: WebView): Int {
        CookieManager.getInstance().flush()
        val found = when (app) {
            MessagingApp.WHATSAPP -> scanWhatsApp(view)
            MessagingApp.INSTAGRAM -> scanInstagram(view)
            else -> error("Unsupported web account")
        }
        check(found.isNotEmpty()) { "No contacts were exposed by this web account." }
        return SocialDirectory(context).save(app, found)
    }

    suspend fun history(context: Context, app: MessagingApp, contact: String, older: Int): String =
        background(context, app) { view ->
            val verified = openThread(view, app, contact)
            val found = linkedSetOf<String>()
            for (ignored in 0 until 8) {
                check(js(view, verified) == true) { "The open conversation could not be verified." }
                val rows = js(view, messageRows(app)) as? JSONArray ?: JSONArray()
                val fresh = (0 until rows.length()).map { rows.optString(it).trim().take(220) }
                    .filter(String::isNotBlank)
                found.addAll(fresh.asReversed())
                if (found.size >= older + 6) break
                js(view, """
                    (() => {
                        const root = document.querySelector('#main') || document.querySelector('main,[role=main]');
                        const pane = [...(root?.querySelectorAll('div') || [])].find(e =>
                            e.scrollHeight > e.clientHeight+8 && /auto|scroll/.test(getComputedStyle(e).overflowY));
                        if (pane) pane.scrollTop -= pane.clientHeight*.8;
                    })()
                """.trimIndent())
                delay(350)
            }
            found.drop(older.coerceAtLeast(0)).take(6).asReversed().joinToString("\n")
                .ifBlank { "No readable web messages were exposed for this part of the chat." }
        }

    suspend fun send(context: Context, app: MessagingApp, contact: String, message: String): String {
        require(message.isNotBlank() && message.length <= 500) { "Give the message text, up to 500 characters." }
        return background(context, app) { view ->
            val verified = openThread(view, app, contact)
            val text = JSONObject.quote(message.trim())
            val editor = if (app == MessagingApp.WHATSAPP) {
                "#main footer [contenteditable=true], #main [data-testid=conversation-compose-box-input]"
            } else "main [contenteditable=true][role=textbox], [role=main] [contenteditable=true][role=textbox]"
            delay(3_000)
            check(js(view, verified) == true) { "The open conversation changed before sending." }
            val before = js(view, messageRows(app)) as? JSONArray ?: JSONArray()
            val beforeCount = (0 until before.length()).count { before.optString(it).trim() == message.trim() }
            val prepared = js(view, """
                (() => {
                    const box = document.querySelector('$editor');
                    if (!box || box.innerText.trim()) return false;
                    box.focus();
                    document.execCommand('insertText', false, $text);
                    return box.innerText.trim() === $text;
                })()
            """.trimIndent())
            check(prepared == true && js(view, verified) == true) { "The verified web composer was unavailable." }
            val sendSelector = if (app == MessagingApp.WHATSAPP) "#main footer" else "main,[role=main]"
            val pressed = js(view, """
                (() => {
                    const box = document.querySelector('$editor');
                    const root = document.querySelector('$sendSelector');
                    if (!box || box.innerText.trim() !== $text || !root) return false;
                    const send = [...root.querySelectorAll('button,[role=button]')].find(e =>
                        e.getClientRects().length && (e.getAttribute('aria-label') === 'Send' ||
                        e.innerText.trim() === 'Send' || e.querySelector('[data-icon=send]')));
                    if (!send) return false;
                    send.click();
                    return true;
                })()
            """.trimIndent())
            check(pressed == true) { "The web app did not expose its Send button." }
            repeat(10) {
                delay(450)
                val rows = js(view, messageRows(app)) as? JSONArray ?: JSONArray()
                val after = (0 until rows.length()).count { rows.optString(it).trim() == message.trim() }
                if (after > beforeCount && js(view, verified) == true) {
                    return@background "${app.displayName} shows the message in the named chat."
                }
            }
            error("Send was unconfirmed. Check the chat before trying again.")
        }
    }

    private suspend fun openThread(view: WebView, app: MessagingApp, contact: String): String {
        require(contact.isNotBlank()) { "Name the exact chat or a saved nickname." }
        if (app == MessagingApp.INSTAGRAM) {
            require(username.matches(contact)) { "Use an exact Instagram username or saved nickname." }
            val address = contact.lowercase()
            view.loadUrl("https://www.instagram.com/$address/")
            waitFor(view, """
                (() => {
                    if (location.pathname.toLowerCase() !== '/$address/') return false;
                    const button = [...document.querySelectorAll('button,[role=button]')]
                        .find(e => e.getClientRects().length && e.innerText.trim() === 'Message');
                    if (!button) return false;
                    button.click(); return true;
                })()
            """.trimIndent())
            val verified = """
                /^\/direct\/t\/[^/]+/.test(location.pathname) &&
                [...document.querySelectorAll('main header a[href], [role=main] header a[href], main [role=banner] a[href]')]
                    .some(e => e.pathname.toLowerCase() === '/$address/')
            """.trimIndent()
            waitFor(view, verified)
            return verified
        }
        val name = JSONObject.quote(contact.trim())
        waitFor(view, """
            (() => {
                const search = [...document.querySelectorAll('#side [contenteditable=true],[data-testid=chat-list-search] [contenteditable=true]')]
                    .find(e=>e.getClientRects().length);
                if (!search) return false;
                search.focus();
                document.execCommand('selectAll',false);
                document.execCommand('insertText',false,$name);
                return search.innerText.trim() === $name;
            })()
        """.trimIndent())
        waitFor(view, """
            (() => {
                const matches = [...document.querySelectorAll('#pane-side span[title],#side [role=row] span[title]')]
                    .filter(e=>e.getClientRects().length && e.getAttribute('title').trim().toLocaleLowerCase()===$name.toLocaleLowerCase());
                const rows = [...new Set(matches.map(e=>e.closest('[role=row],[role=listitem]')||e))];
                if (rows.length!==1) return false;
                rows[0].click();return true;
            })()
        """.trimIndent())
        val verified = """
            [...document.querySelectorAll('#main header span[title],#main header [data-testid=conversation-info-header-chat-title]')]
                .some(e => (e.getAttribute('title')||e.innerText).trim().toLocaleLowerCase()===$name.toLocaleLowerCase())
        """.trimIndent()
        waitFor(view, verified)
        return verified
    }

    private fun messageRows(app: MessagingApp): String = if (app == MessagingApp.WHATSAPP) {
        "[...document.querySelectorAll('#main .message-in .selectable-text,#main .message-out .selectable-text')].map(e=>e.innerText.trim())"
    } else {
        """
            [...document.querySelectorAll('main [role=row],[role=main] [role=row]')]
                .filter(e=>e.querySelector('[aria-label^="Reply to message from "]'))
                .map(e=>e.innerText.trim())
        """.trimIndent()
    }

    private suspend fun scanWhatsApp(view: WebView): List<SocialContact> {
        waitFor(view, """
            (() => {
                const button = document.querySelector('[aria-label="New chat"], [title="New chat"], [data-icon="new-chat-outline"]');
                if (!button) return false;
                (button.closest('button,[role=button]') || button).click();
                return true;
            })()
        """)
        delay(850)
        return scanRows(view, """
            const root = document.querySelector('[data-testid="drawer-left"]') ||
                document.querySelector('[role="dialog"]') || document.querySelector('#side');
            if (!root) return null;
            const rows = [...root.querySelectorAll('[role="listitem"] span[title],[role="row"] span[title],[data-testid="cell-frame-title"] span[title]')];
            const values = rows.map(row => ({name:row.getAttribute('title') || ''}));
        """)
    }

    private suspend fun scanInstagram(view: WebView): List<SocialContact> {
        val owner = js(view, ownProfile) as? String ?: ""
        check(username.matches(owner)) { "Instagram profile could not be verified." }
        val contacts = mutableListOf<SocialContact>()
        for (list in listOf("following", "followers")) {
            view.loadUrl("https://www.instagram.com/$owner/")
            waitFor(view, """
                (() => {
                    if (location.pathname.toLowerCase() !== '/${owner.lowercase()}/') return false;
                    const link = document.querySelector('a[href$="/$list/"]');
                    if (!link) return false;
                    link.click();
                    return true;
                })()
            """)
            waitFor(view, "Boolean(document.querySelector('[role=dialog]'))")
            contacts += scanRows(view, """
                const root = document.querySelector('[role="dialog"]');
                if (!root) return null;
                const links = [...root.querySelectorAll('a[href]')];
                const values = links.flatMap(link => {
                    const match = link.pathname.match(/^\/([a-z0-9._]{1,30})\/$/i);
                    if (!match || !link.textContent.trim()) return [];
                    const handle = match[1];
                    let name = '';
                    for (let parent=link.parentElement, i=0; parent && i<3; parent=parent.parentElement,i++) {
                        const lines = parent.innerText.split('\n').map(s=>s.trim()).filter(Boolean);
                        if (lines[0]===handle && lines.length===2 && !/^(follow|following|remove)$/i.test(lines[1])) {
                            name=lines[1];break;
                        }
                    }
                    return [{username:handle,name:name||handle}];
                });
            """)
        }
        return contacts
    }

    private suspend fun scanRows(view: WebView, extract: String): List<SocialContact> {
        val found = linkedMapOf<String, SocialContact>()
        var stable = 0
        repeat(80) {
            val result = js(view, """
                (() => {
                    $extract
                    const pane = [root, ...root.querySelectorAll('div')].find(n =>
                        n.scrollHeight > n.clientHeight + 5 && /auto|scroll/.test(getComputedStyle(n).overflowY));
                    if (pane) pane.scrollTop += Math.max(pane.clientHeight * .78, 100);
                    return {values, end:!pane || pane.scrollTop >= pane.scrollHeight-pane.clientHeight-5};
                })()
            """.trimIndent()) as? JSONObject
            val before = found.size
            val values = result?.optJSONArray("values") ?: JSONArray()
            for (index in 0 until values.length()) {
                val row = values.getJSONObject(index)
                val handle = row.optString("username").lowercase()
                val name = row.optString("name").trim().take(120)
                if (name.isBlank() || (handle.isNotBlank() && !username.matches(handle))) continue
                val key = handle.ifBlank { name.lowercase() }
                val previous = found[key]
                if (previous == null || previous.name == previous.username) found[key] = SocialContact(name, handle)
            }
            stable = if (result?.optBoolean("end") == true && found.size == before) stable + 1 else 0
            if (stable >= 3) return found.values.toList()
            delay(350)
        }
        return found.values.toList()
    }

    private suspend fun <T> background(context: Context, app: MessagingApp, operation: suspend (WebView) -> T): T =
        operations.getValue(app).withLock {
            withContext(Dispatchers.Main) {
                var failed = false
                val view = create(context.applicationContext, app) { failed = true }
                try {
                    val width = View.MeasureSpec.makeMeasureSpec(1200, View.MeasureSpec.EXACTLY)
                    val height = View.MeasureSpec.makeMeasureSpec(1000, View.MeasureSpec.EXACTLY)
                    view.measure(width, height)
                    view.layout(0, 0, 1200, 1000)
                    view.loadUrl(address(app))
                    repeat(32) {
                        check(!failed) { "Android stopped the web renderer. Try again." }
                        if (linked(view, app)) return@withContext operation(view)
                        delay(500)
                    }
                    val location = Uri.parse(view.url.orEmpty())
                    val expected = Uri.parse(address(app)).host
                    check(location.host == expected) {
                        "${app.displayName} Web did not open its linked account page on Android."
                    }
                    error("${app.displayName} Web did not show a signed-in inbox. Open its Android login in Settings and check the page.")
                } finally {
                    if (!failed) destroy(view)
                }
            }
        }

    private suspend fun waitFor(view: WebView, script: String) {
        repeat(24) {
            if (js(view, script.trimIndent()) == true) return
            delay(450)
        }
        error("The web page did not expose the expected control.")
    }

    private suspend fun js(view: WebView, script: String): Any? =
        kotlinx.coroutines.withTimeoutOrNull(3000) {
            suspendCancellableCoroutine { continuation ->
                view.evaluateJavascript(script) { result ->
                    if (continuation.isActive) continuation.resume(runCatching { JSONTokener(result).nextValue() }.getOrNull())
                }
            }
        }
}
