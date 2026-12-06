package com.hedremo.jarvisremote

import android.annotation.SuppressLint
import android.os.Bundle
import android.view.ViewGroup
import android.webkit.WebResourceRequest
import android.webkit.JavascriptInterface
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch
import java.io.File

/** Displays the authenticated GLB handoff inside VESPER, with no remote viewer CDN. */
class ModelViewerActivity : AppCompatActivity() {
    companion object {
        const val EXTRA_MODEL_PATH = "model_path"
        const val EXTRA_MODEL_NAME = "model_name"
        const val EXTRA_MODEL_ID = "model_id"
    }

    private lateinit var viewer: WebView

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val path = intent.getStringExtra(EXTRA_MODEL_PATH) ?: return finish()
        val model = File(path).canonicalFile
        val jobId = intent.getStringExtra(EXTRA_MODEL_ID)
        if (!model.isFile || model.parentFile != cacheDir.canonicalFile || model.extension != "glb") {
            finish()
            return
        }

        val layout = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val title = TextView(this).apply {
            text = "‹  ${intent.getStringExtra(EXTRA_MODEL_NAME) ?: "VESPER model"}"
            textSize = 18f
            setTextColor(0xffdcefff.toInt())
            setBackgroundColor(0xff0b1925.toInt())
            setPadding(24, 28, 24, 28)
            setOnClickListener { finish() }
        }
        layout.addView(title)
        viewer = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = false
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            setBackgroundColor(0xff07121c.toInt())
            if (jobId != null && jobId.matches(Regex("[a-f0-9]{32}"))) {
                val poses = Channel<DoubleArray>(Channel.CONFLATED)
                lifecycleScope.launch {
                    for (pose in poses) NetworkManager.publishModelPose(jobId, pose[0], pose[1], pose[2])
                }
                addJavascriptInterface(object {
                    @JavascriptInterface
                    fun publish(theta: Double, phi: Double, zoom: Double) {
                        if (theta.isFinite() && phi.isFinite() && zoom.isFinite()) {
                            poses.trySend(doubleArrayOf(theta, phi, zoom))
                        }
                    }
                }, "VesperModelPose")
            }
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
                    request.url.scheme != "https" || request.url.host != "vesper.local"

                override fun shouldInterceptRequest(view: WebView?, request: WebResourceRequest?): WebResourceResponse? {
                    val uri = request?.url ?: return null
                    if (uri.scheme != "https" || uri.host != "vesper.local")
                        return WebResourceResponse("text/plain", "UTF-8", 403, "Forbidden", emptyMap(), "".byteInputStream())
                    return when (uri.path) {
                        "/", "/index.html" -> WebResourceResponse("text/html", "UTF-8", assets.open("model-viewer.html"))
                        "/model-viewer.js" -> WebResourceResponse("application/javascript", "UTF-8", assets.open("model-viewer.js"))
                        "/model.glb" -> WebResourceResponse("model/gltf-binary", null, model.inputStream())
                        else -> WebResourceResponse("text/plain", "UTF-8", 404, "Not Found", emptyMap(), "".byteInputStream())
                    }
                }
            }
            loadUrl("https://vesper.local/index.html")
        }
        layout.addView(viewer, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(layout)
    }

    override fun onDestroy() {
        if (::viewer.isInitialized) viewer.destroy()
        super.onDestroy()
    }
}
