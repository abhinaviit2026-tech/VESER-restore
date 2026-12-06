package com.hedremo.jarvisremote

import android.os.Bundle
import androidx.appcompat.app.AppCompatActivity
import androidx.recyclerview.widget.LinearLayoutManager
import com.hedremo.jarvisremote.databinding.ActivityHistoryBinding
import com.hedremo.jarvisremote.ui.CommandHistoryAdapter

/**
 * HistoryActivity — shows the log of every command sent this session
 * and JARVIS's replies. Useful for reviewing what was done remotely.
 */
class HistoryActivity : AppCompatActivity() {

    private lateinit var binding: ActivityHistoryBinding
    private val adapter = CommandHistoryAdapter()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityHistoryBinding.inflate(layoutInflater)
        setContentView(binding.root)

        binding.btnBack.setOnClickListener { finish() }

        binding.rvHistory.layoutManager =
            LinearLayoutManager(this, LinearLayoutManager.VERTICAL, true)
        binding.rvHistory.adapter = adapter

        // Load from the in-memory history held in CommandStore
        adapter.submitList(CommandStore.history.toList())

        binding.btnClear.setOnClickListener {
            CommandStore.history.clear()
            adapter.submitList(emptyList())
        }
    }
}
