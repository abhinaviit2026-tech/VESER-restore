package com.hedremo.jarvisremote

import com.hedremo.jarvisremote.network.NetworkManager
import android.os.Bundle
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.RecyclerView
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import com.google.android.material.card.MaterialCardView
import com.hedremo.jarvisremote.databinding.ActivityAppsBinding
import kotlinx.coroutines.launch

class AppsActivity : AppCompatActivity() {

    private lateinit var binding: ActivityAppsBinding
    private var openMode = true  // true = open, false = close

    data class AppItem(val name: String, val emoji: String, val command: String)

    private val apps = listOf(
        AppItem("VS Code",      "⌨",  "vs code"),
        AppItem("Chrome",       "🌐", "chrome"),
        AppItem("YouTube",      "▶",  "youtube"),
        AppItem("Spotify",      "🎵", "spotify"),
        AppItem("WhatsApp",     "💬", "whatsapp"),
        AppItem("Discord",      "🎮", "discord"),
        AppItem("Notepad",      "📝", "notepad"),
        AppItem("File Explorer","📂", "file explorer"),
        AppItem("Calculator",   "🧮", "calculator"),
        AppItem("TradingView",  "📈", "tradingview"),
        AppItem("GitHub",       "🐙", "github"),
        AppItem("Gemini",       "✨", "gemini"),
        AppItem("Claude",       "🤖", "claude"),
        AppItem("ChatGPT",      "💡", "chatgpt"),
        AppItem("Terminal",     "⚡", "terminal"),
        AppItem("Task Manager", "📊", "task manager"),
        AppItem("Settings",     "⚙",  "settings"),
        AppItem("Paint",        "🎨", "paint"),
        AppItem("Outlook",      "📧", "outlook"),
        AppItem("Teams",        "👥", "teams"),
        AppItem("Zoom",         "📹", "zoom"),
        AppItem("VLC",          "🎬", "vlc"),
        AppItem("Snipping",     "✂",  "snipping tool"),
        AppItem("PowerShell",   "💻", "powershell"),
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityAppsBinding.inflate(layoutInflater)
        setContentView(binding.root)

        binding.btnBack.setOnClickListener { finish() }
        setupModeToggle()
        setupAppGrid()
        setupSearch()
        setupSendButton()
    }

    private fun setupModeToggle() {
        binding.toggleOpenClose.addOnButtonCheckedListener { _, checkedId, isChecked ->
            if (isChecked) openMode = checkedId == R.id.btnOpenMode
        }
        binding.toggleOpenClose.check(R.id.btnOpenMode)
    }

    private fun setupAppGrid() {
        binding.rvApps.layoutManager = GridLayoutManager(this, 3)
        binding.rvApps.adapter = AppGridAdapter(apps) { app ->
            val action = if (openMode) "open" else "close"
            val command = "$action ${app.command}"
            sendCommand(command)
        }
    }

    private fun setupSearch() {
        binding.etAppSearch.setOnEditorActionListener { v, _, _ ->
            val query = v.text.toString().trim()
            if (query.isNotEmpty()) {
                val action = if (openMode) "open" else "close"
                sendCommand("$action $query")
            }
            true
        }
    }

    private fun setupSendButton() {
        binding.btnSendAppCommand.setOnClickListener {
            val query = binding.etAppSearch.text?.toString()?.trim() ?: ""
            if (query.isEmpty()) { Toast.makeText(this, "Enter app name", Toast.LENGTH_SHORT).show(); return@setOnClickListener }
            val action = if (openMode) "open" else "close"
            sendCommand("$action $query")
        }
    }

    private fun sendCommand(command: String) {
        Toast.makeText(this, "Sending: $command", Toast.LENGTH_SHORT).show()
        lifecycleScope.launch {
            val result = NetworkManager.sendCommand(command)
            runOnUiThread {
                result.fold(
                    onSuccess = { Toast.makeText(this@AppsActivity, it, Toast.LENGTH_LONG).show() },
                    onFailure = { Toast.makeText(this@AppsActivity, "Error: ${it.message}", Toast.LENGTH_LONG).show() }
                )
            }
        }
    }

    // ── RecyclerView Adapter ──────────────────────────────────────────────────

    inner class AppGridAdapter(
        private val items: List<AppItem>,
        private val onClick: (AppItem) -> Unit
    ) : RecyclerView.Adapter<AppGridAdapter.VH>() {

        inner class VH(view: View) : RecyclerView.ViewHolder(view) {
            val card: MaterialCardView = view.findViewById(R.id.cardApp)
            val emoji: TextView = view.findViewById(R.id.tvAppEmoji)
            val name: TextView = view.findViewById(R.id.tvAppName)
        }

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
            val view = LayoutInflater.from(parent.context)
                .inflate(R.layout.item_app_card, parent, false)
            return VH(view)
        }

        override fun onBindViewHolder(holder: VH, position: Int) {
            val app = items[position]
            holder.emoji.text = app.emoji
            holder.name.text = app.name
            holder.card.setOnClickListener { onClick(app) }
        }

        override fun getItemCount() = items.size
    }
}