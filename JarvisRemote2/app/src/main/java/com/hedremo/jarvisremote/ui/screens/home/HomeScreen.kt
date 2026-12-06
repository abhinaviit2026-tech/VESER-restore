package com.hedremo.jarvisremote.ui.screens.home

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.os.Handler
import android.os.Looper
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.view.ViewGroup
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.viewinterop.AndroidView
import androidx.navigation.NavController
import androidx.webkit.WebViewAssetLoader
import com.hedremo.jarvisremote.gemini.GeminiLiveClient
import com.hedremo.jarvisremote.service.VesperService
import kotlinx.coroutines.delay

/**
 * The home experience is intentionally web-based.  The rest of the application remains native
 * Compose, while this screen hosts the supplied ring/orb/aura and dock design in a WebView.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
internal fun HomeScreen(navController: NavController, cache: HomeWebViewCache) {
    val webView = remember { mutableStateOf<WebView?>(null) }

    key(cache.rendererGeneration.intValue) { AndroidView(
        modifier = Modifier.fillMaxSize(),
        factory = { context ->
            cache.view?.let { cached ->
                cached.onResume()
                webView.value = cached
                return@AndroidView cached
            }

            val assetLoader = WebViewAssetLoader.Builder()
                .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(context))
                .build()
            WebView(context).apply {
                setBackgroundColor(Color.rgb(12, 9, 19))
                isVerticalScrollBarEnabled = false
                isHorizontalScrollBarEnabled = false
                overScrollMode = WebView.OVER_SCROLL_NEVER
                settings.javaScriptEnabled = true
                settings.domStorageEnabled = true
                settings.mediaPlaybackRequiresUserGesture = false
                settings.allowFileAccess = false
                settings.allowContentAccess = false
                webChromeClient = WebChromeClient()
                webViewClient = object : WebViewClient() {
                    override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                        (view.parent as? ViewGroup)?.removeView(view)
                        if (cache.view === view) cache.view = null
                        if (webView.value === view) webView.value = null
                        cache.failedView = view
                        view.destroy()
                        cache.rendererGeneration.intValue++
                        return true
                    }

                    override fun onPageFinished(view: WebView, url: String) {
                        view.evaluateJavascript(
                            "window.setVesperHomeState?.(${GeminiLiveClient.liveSpeaking},${GeminiLiveClient.liveConnected});", null
                        )
                    }

                    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
                        !isBundledAsset(request)

                    private fun isBundledAsset(request: WebResourceRequest): Boolean =
                        request.url.scheme == "https" &&
                            request.url.host == "appassets.androidplatform.net" &&
                            request.url.path.orEmpty().startsWith("/assets/")


                    override fun shouldInterceptRequest(
                        view: WebView,
                        request: WebResourceRequest
                    ): WebResourceResponse? = if (isBundledAsset(request)) {
                        assetLoader.shouldInterceptRequest(request.url)
                    } else if (request.isForMainFrame || request.url.host != "fonts.googleapis.com" &&
                        request.url.host != "fonts.gstatic.com") {
                        WebResourceResponse("text/plain", "UTF-8", null)
                    } else null
                }
                addJavascriptInterface(HomeBridge(context, navController), "VesperAndroid")
                val suffix = if (HomeWebViewCache.introStarted) "?resume=1" else ""
                HomeWebViewCache.introStarted = true
                loadUrl("https://appassets.androidplatform.net/assets/vesper-react/index.html" + suffix)
                cache.view = this
                webView.value = this
            }
        },
        update = { webView.value = it },
        onRelease = {
            if (it !== cache.failedView) it.onPause()
            if (webView.value === it) webView.value = null
        },
    ) }

    LaunchedEffect(Unit) {
        var previousWebView: WebView? = null
        var previousState: Pair<Boolean, Boolean>? = null
        while (true) {
            val current = webView.value
            val state = GeminiLiveClient.liveSpeaking to GeminiLiveClient.liveConnected
            if (current != null && (current !== previousWebView || state != previousState)) {
                current.evaluateJavascript(
                    "window.setVesperHomeState?.(${state.first},${state.second});", null
                )
                previousWebView = current
                previousState = state
            }
            delay(120)
        }
    }

}

internal class HomeWebViewCache {
    val rendererGeneration = mutableIntStateOf(0)
    var failedView: WebView? = null
    companion object { var introStarted = false }
    var view: WebView? = null

    fun destroy() {
        view?.apply {
            removeJavascriptInterface("VesperAndroid")
            stopLoading()
            destroy()
        }
        view = null
    }
}

private class HomeBridge(
    private val context: Context,
    private val navController: NavController
) {
    private val mainHandler = Handler(Looper.getMainLooper())

    @JavascriptInterface
    fun wake() {
        context.startForegroundService(
            Intent(context, VesperService::class.java).setAction(VesperService.ACTION_START)
        )
    }

    @JavascriptInterface
    fun navigate(route: String) {
        val allowed = setOf(
            "chat", "schedule", "cowork", "pc_remote_hub", "plan", "contacts", "settings"
        )
        if (route in allowed) mainHandler.post { navController.navigate(route) }
    }
}
