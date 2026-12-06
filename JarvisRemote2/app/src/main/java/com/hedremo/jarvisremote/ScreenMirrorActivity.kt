package com.hedremo.jarvisremote

import android.annotation.SuppressLint
import android.content.pm.ActivityInfo
import android.graphics.BitmapFactory
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Base64
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.view.WindowManager
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.hedremo.jarvisremote.databinding.ActivityScreenMirrorBinding
import com.hedremo.jarvisremote.network.StreamManager
import kotlinx.coroutines.*

/**
 * ScreenMirrorActivity — Real-time screen mirror
 *
 * THREE rendering modes:
 *  1. WS Real-Time — binary JPEG over WebSocket, ACK-based flow control,
 *                     server adapts quality to network speed. SMOOTHEST.
 *  2. WebView MJPEG — loads stream URL in WebView, browser decodes.
 *  3. ImageView poll — fallback, snapshot polling.
 *
 * Touch handling maps Poco Pad 12" touch -> laptop screen coordinates.
 * Landscape mode for gaming (16:9 fill).
 */
class ScreenMirrorActivity : AppCompatActivity() {

    private lateinit var binding: ActivityScreenMirrorBinding
    private var isStreaming = false
    private var streamJob: Job? = null
    private var reconnectJob: Job? = null

    private var laptopW = 1920
    private var laptopH = 1080

    private var frameCount = 0
    private var fpsStartTime = System.currentTimeMillis()
    private val fpsHandler = Handler(Looper.getMainLooper())

    // 0 = WS Real-Time, 1 = WebView MJPEG, 2 = ImageView polling
    private var mode = 0

    @SuppressLint("ClickableViewAccessibility", "SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityScreenMirrorBinding.inflate(layoutInflater)
        setContentView(binding.root)

        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        setupWebView()

        binding.btnBack.setOnClickListener { finish() }
        binding.btnToggleStream.setOnClickListener { toggleStream() }
        binding.btnLandscape.setOnClickListener { toggleLandscape() }
        binding.btnModeWs.setOnClickListener { switchMode(0) }
        binding.btnModeWebview.setOnClickListener { switchMode(1) }
        binding.btnModeImageview.setOnClickListener { switchMode(2) }

        binding.btnQ15.setOnClickListener { applyConfig(30, 15, "15FPS") }
        binding.btnQ30.setOnClickListener { applyConfig(50, 30, "30FPS") }
        binding.btnQ60.setOnClickListener { applyConfig(65, 60, "60FPS") }

        lifecycleScope.launch {
            StreamManager.getScreenInfo().fold(
                onSuccess = { laptopW = it.first; laptopH = it.second },
                onFailure = {}
            )
        }

        switchMode(0) // default to real-time WS mode
        setupTouchControl()
        setupKeyboard()
        startFpsCounter()
    }

    // ── WebView Setup ─────────────────────────────────────────────────────────

    @SuppressLint("SetJavaScriptEnabled")
    private fun setupWebView() {
        binding.webViewStream.apply {
            settings.apply {
                javaScriptEnabled = true
                loadWithOverviewMode = true
                useWideViewPort = true
                cacheMode = WebSettings.LOAD_NO_CACHE
                mediaPlaybackRequiresUserGesture = false
                builtInZoomControls = false
                displayZoomControls = false
            }
            webViewClient = WebViewClient()
            webChromeClient = WebChromeClient()
        }
    }

    // ── Mode Switch ───────────────────────────────────────────────────────────

    private fun switchMode(newMode: Int) {
        val wasStreaming = isStreaming
        if (wasStreaming) stopStream()
        mode = newMode

        binding.webViewStream.visibility = if (mode == 1) View.VISIBLE else View.GONE
        binding.ivScreen.visibility = if (mode == 0 || mode == 2) View.VISIBLE else View.GONE

        binding.btnModeWs.alpha = if (mode == 0) 1f else 0.5f
        binding.btnModeWebview.alpha = if (mode == 1) 1f else 0.5f
        binding.btnModeImageview.alpha = if (mode == 2) 1f else 0.5f

        if (wasStreaming) startStream()
    }

    // ── Config ────────────────────────────────────────────────────────────────

    private fun applyConfig(quality: Int, fps: Int, label: String) {
        lifecycleScope.launch {
            StreamManager.updateConfig(quality = quality, fps = fps)
            runOnUiThread {
                binding.tvQuality.text = label
                Toast.makeText(this@ScreenMirrorActivity, "Quality: $label", Toast.LENGTH_SHORT).show()
            }
        }
    }

    // ── Stream Control ────────────────────────────────────────────────────────

    private fun toggleStream() {
        if (isStreaming) stopStream() else startStream()
    }

    private fun startStream() {
        isStreaming = true
        binding.btnToggleStream.text = "⏹ Stop"
        binding.tvStreamStatus.text = "● LIVE"
        binding.tvStreamStatus.setTextColor(getColor(R.color.jarvis_green))
        binding.tvHint.visibility = View.GONE

        when (mode) {
            0 -> startWsStream()
            1 -> {
                val url = "${StreamManager.streamBaseUrl}/stream/mjpeg"
                binding.webViewStream.loadUrl(url, mapOf("X-Jarvis-Token" to StreamManager.authToken))
            }
            2 -> startPollingStream()
        }
    }

    /** Mode 0: WebSocket real-time binary JPEG with ACK flow control. */
    private fun startWsStream() {
        StreamManager.openWebSocket(object : StreamManager.FrameListener {
            override fun onFrame(jpeg: ByteArray, acknowledge: () -> Unit) {
                val bmp = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size)
                if (bmp != null) {
                    runOnUiThread {
                        binding.ivScreen.setImageBitmap(bmp)
                        frameCount++
                        acknowledge()
                    }
                } else acknowledge()
            }

            override fun onStateChange(connected: Boolean) {
                runOnUiThread {
                    if (connected) {
                        reconnectJob?.cancel()
                        binding.tvStreamStatus.text = "● LIVE (WS)"
                        binding.tvStreamStatus.setTextColor(getColor(R.color.jarvis_green))
                    } else if (isStreaming) {
                        binding.tvStreamStatus.text = "○ Reconnecting…"
                        binding.tvStreamStatus.setTextColor(getColor(R.color.text_dim))
                        // auto-reconnect after short delay
                        reconnectJob?.cancel()
                        reconnectJob = lifecycleScope.launch {
                            delay(800)
                            if (isStreaming && mode == 0) startWsStream()
                        }
                    }
                }
            }
        })
    }

    /** Mode 2: ImageView snapshot polling fallback. */
    private fun startPollingStream() {
        streamJob = lifecycleScope.launch(Dispatchers.IO) {
            while (isActive && isStreaming) {
                try {
                    StreamManager.getSnapshot().fold(
                        onSuccess = { b64 ->
                            val bytes = Base64.decode(b64, Base64.DEFAULT)
                            val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                            if (bmp != null) {
                                withContext(Dispatchers.Main) {
                                    binding.ivScreen.setImageBitmap(bmp)
                                    frameCount++
                                }
                            }
                        },
                        onFailure = { delay(200) }
                    )
                    delay(33)
                } catch (e: CancellationException) {
                    break
                } catch (e: Exception) {
                    delay(500)
                }
            }
        }
    }

    private fun stopStream() {
        isStreaming = false
        reconnectJob?.cancel()
        streamJob?.cancel()
        StreamManager.closeWebSocket()
        binding.webViewStream.loadUrl("about:blank")
        binding.btnToggleStream.text = "▶ Start Mirror"
        binding.tvStreamStatus.text = "○ Stopped"
        binding.tvStreamStatus.setTextColor(getColor(R.color.text_dim))
        binding.tvFps.text = "FPS: —"
    }

    // ── Landscape ─────────────────────────────────────────────────────────────

    private fun toggleLandscape() {
        requestedOrientation =
            if (requestedOrientation == ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE)
                ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
            else
                ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE

        binding.btnLandscape.text =
            if (requestedOrientation == ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE)
                "📱 Portrait" else "🔄 Landscape"
    }

    // ── FPS Counter ───────────────────────────────────────────────────────────

    private fun startFpsCounter() {
        fpsHandler.postDelayed(object : Runnable {
            override fun run() {
                val elapsed = (System.currentTimeMillis() - fpsStartTime) / 1000f
                if (elapsed > 0 && frameCount > 0) {
                    val fps = (frameCount / elapsed).toInt()
                    binding.tvFps.text = "FPS: $fps"
                    frameCount = 0
                    fpsStartTime = System.currentTimeMillis()
                }
                fpsHandler.postDelayed(this, 1000)
            }
        }, 1000)
    }

    // ── Touch Control ─────────────────────────────────────────────────────────

    @SuppressLint("ClickableViewAccessibility")
    private fun setupTouchControl() {
        var downX = 0f; var downY = 0f
        var touchDownMs = 0L
        var lastTapMs = 0L

        val scaleDetector = ScaleGestureDetector(this,
            object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
                override fun onScale(d: ScaleGestureDetector): Boolean {
                    val dir = if (d.scaleFactor > 1f) "up" else "down"
                    lifecycleScope.launch {
                        StreamManager.sendMouse(0, 0, "scroll", dir, 4)
                    }
                    return true
                }
            })

        val touchListener = View.OnTouchListener { view, event ->
            scaleDetector.onTouchEvent(event)

            val vW = view.width.toFloat()
            val vH = view.height.toFloat()
            val lx = ((event.x / vW) * laptopW).toInt().coerceIn(0, laptopW)
            val ly = ((event.y / vH) * laptopH).toInt().coerceIn(0, laptopH)

            when (event.action) {
                MotionEvent.ACTION_DOWN -> {
                    downX = event.x; downY = event.y
                    touchDownMs = System.currentTimeMillis()
                    lifecycleScope.launch { StreamManager.sendMouse(lx, ly, "move") }
                }
                MotionEvent.ACTION_MOVE -> {
                    if (!scaleDetector.isInProgress) {
                        lifecycleScope.launch { StreamManager.sendMouse(lx, ly, "move") }
                    }
                }
                MotionEvent.ACTION_UP -> {
                    val hold = System.currentTimeMillis() - touchDownMs
                    val moved = Math.abs(event.x - downX) + Math.abs(event.y - downY)
                    val now = System.currentTimeMillis()

                    when {
                        hold > 600 && moved < 25 -> {
                            lifecycleScope.launch { StreamManager.sendMouse(lx, ly, "right_click") }
                            Toast.makeText(this, "Right Click", Toast.LENGTH_SHORT).show()
                        }
                        now - lastTapMs < 280 && moved < 25 -> {
                            lifecycleScope.launch { StreamManager.sendMouse(lx, ly, "double_click") }
                            Toast.makeText(this, "Double Click", Toast.LENGTH_SHORT).show()
                        }
                        moved < 25 && hold < 500 -> {
                            lifecycleScope.launch { StreamManager.sendMouse(lx, ly, "click") }
                        }
                    }
                    lastTapMs = now
                }
            }
            false
        }

        binding.ivScreen.setOnTouchListener(touchListener)
        binding.webViewStream.setOnTouchListener { view, event ->
            touchListener.onTouch(view, event)
            false
        }
    }

    // ── Keyboard ──────────────────────────────────────────────────────────────

    private fun setupKeyboard() {
        fun hk(keys: List<String>, label: String) {
            lifecycleScope.launch {
                StreamManager.sendHotkey(keys)
                runOnUiThread { Toast.makeText(this@ScreenMirrorActivity, label, Toast.LENGTH_SHORT).show() }
            }
        }
        fun pk(key: String, label: String) {
            lifecycleScope.launch {
                StreamManager.sendKey(key)
                runOnUiThread { Toast.makeText(this@ScreenMirrorActivity, label, Toast.LENGTH_SHORT).show() }
            }
        }

        binding.btnCopy.setOnClickListener      { hk(listOf("ctrl","c"), "Copy") }
        binding.btnPaste.setOnClickListener     { hk(listOf("ctrl","v"), "Paste") }
        binding.btnUndo.setOnClickListener      { hk(listOf("ctrl","z"), "Undo") }
        binding.btnRedo.setOnClickListener      { hk(listOf("ctrl","y"), "Redo") }
        binding.btnSelectAll.setOnClickListener { hk(listOf("ctrl","a"), "Select All") }
        binding.btnAltTab.setOnClickListener    { hk(listOf("alt","tab"), "Alt+Tab") }
        binding.btnAltF4.setOnClickListener     { hk(listOf("alt","f4"), "Alt+F4") }
        binding.btnWinD.setOnClickListener      { hk(listOf("win","d"), "Show Desktop") }
        binding.btnEsc.setOnClickListener       { pk("esc", "ESC") }
        binding.btnEnter.setOnClickListener     { pk("enter", "Enter") }
        binding.btnTab.setOnClickListener       { pk("tab", "Tab") }
        binding.btnDelete.setOnClickListener    { pk("delete", "Delete") }

        binding.btnSendText.setOnClickListener {
            val text = binding.etKeyboardInput.text?.toString() ?: ""
            if (text.isNotBlank()) {
                lifecycleScope.launch {
                    StreamManager.sendType(text)
                    runOnUiThread { binding.etKeyboardInput.setText("") }
                }
            }
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        stopStream()
        fpsHandler.removeCallbacksAndMessages(null)
        binding.webViewStream.destroy()
    }
}
