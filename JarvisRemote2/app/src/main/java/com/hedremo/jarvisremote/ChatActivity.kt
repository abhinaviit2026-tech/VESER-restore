package com.hedremo.jarvisremote

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.hedremo.jarvisremote.databinding.ActivityChatBinding
import com.hedremo.jarvisremote.network.NetworkManager
import kotlinx.coroutines.launch

data class ChatMessage(val text: String, val isUser: Boolean)

class ChatActivity : AppCompatActivity() {

    private lateinit var binding: ActivityChatBinding
    private val messages = mutableListOf<ChatMessage>()
    private lateinit var adapter: ChatAdapter

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityChatBinding.inflate(layoutInflater)
        setContentView(binding.root)

        binding.btnBack.setOnClickListener { finish() }

        // Setup RecyclerView
        adapter = ChatAdapter(messages)
        binding.rvChat.layoutManager = LinearLayoutManager(this).apply {
            stackFromEnd = true
        }
        binding.rvChat.adapter = adapter

        // Add welcome message
        addMessage(ChatMessage("At your service, Sir. What can I do for you?", false))

        // Send button
        binding.btnSend.setOnClickListener { sendMessage() }

        // Enter key
        binding.etMessage.setOnEditorActionListener { _, _, _ ->
            sendMessage(); true
        }

        // Quick command chips
        binding.chipOpenVscode.setOnClickListener   { sendText("open vs code") }
        binding.chipSystemStatus.setOnClickListener { sendText("system status") }
        binding.chipScreenshot.setOnClickListener   { sendText("screenshot") }
        binding.chipYoutube.setOnClickListener      { sendText("open youtube") }
        binding.chipLock.setOnClickListener         { sendText("lock") }
        binding.chipChrome.setOnClickListener       { sendText("open chrome") }
    }

    private fun sendMessage() {
        val text = binding.etMessage.text?.toString()?.trim() ?: ""
        if (text.isBlank()) return
        binding.etMessage.setText("")
        sendText(text)
    }

    private fun sendText(text: String) {
        addMessage(ChatMessage(text, true))
        binding.typingIndicator.visibility = View.VISIBLE

        lifecycleScope.launch {
            // Try /chat endpoint first for conversational replies
            val result = NetworkManager.sendChat(text)
            runOnUiThread {
                binding.typingIndicator.visibility = View.GONE
                result.fold(
                    onSuccess = { reply ->
                        addMessage(ChatMessage(reply, false))
                    },
                    onFailure = { err ->
                        addMessage(ChatMessage("Error: ${err.message}", false))
                    }
                )
            }
        }
    }

    private fun addMessage(msg: ChatMessage) {
        messages.add(msg)
        adapter.notifyItemInserted(messages.size - 1)
        binding.rvChat.smoothScrollToPosition(messages.size - 1)
    }

    // ── Adapter ───────────────────────────────────────────────────────────────

    inner class ChatAdapter(private val items: List<ChatMessage>) :
        RecyclerView.Adapter<ChatAdapter.VH>() {

        inner class VH(view: View) : RecyclerView.ViewHolder(view) {
            val tvMessage: TextView = view.findViewById(R.id.tvChatMessage)
        }

        override fun getItemViewType(position: Int) =
            if (items[position].isUser) 1 else 0

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
            val layout = if (viewType == 1) R.layout.item_chat_user
            else R.layout.item_chat_jarvis
            val view = LayoutInflater.from(parent.context).inflate(layout, parent, false)
            return VH(view)
        }

        override fun onBindViewHolder(holder: VH, position: Int) {
            holder.tvMessage.text = items[position].text
        }

        override fun getItemCount() = items.size
    }
}