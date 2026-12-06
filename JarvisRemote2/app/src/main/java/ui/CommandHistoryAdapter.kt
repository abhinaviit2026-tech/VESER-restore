package com.hedremo.jarvisremote.ui

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.core.content.ContextCompat
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.ListAdapter
import androidx.recyclerview.widget.RecyclerView
import com.hedremo.jarvisremote.R
import com.hedremo.jarvisremote.model.Command

/**
 * RecyclerView adapter showing command history (sent command + JARVIS reply).
 * Uses ListAdapter + DiffUtil for efficient updates.
 */
class CommandHistoryAdapter :
    ListAdapter<Command, CommandHistoryAdapter.VH>(DiffCallback()) {

    inner class VH(view: View) : RecyclerView.ViewHolder(view) {
        val tvTime:    TextView = view.findViewById(R.id.tvHistoryTime)
        val tvCommand: TextView = view.findViewById(R.id.tvHistoryCommand)
        val tvReply:   TextView = view.findViewById(R.id.tvHistoryReply)
        val tvSource:  TextView = view.findViewById(R.id.tvHistorySource)
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
        val view = LayoutInflater.from(parent.context)
            .inflate(R.layout.item_command_history, parent, false)
        return VH(view)
    }

    override fun onBindViewHolder(holder: VH, position: Int) {
        val cmd = getItem(position)
        holder.tvTime.text    = cmd.formattedTime
        holder.tvCommand.text = cmd.text
        holder.tvReply.text   = cmd.reply.ifEmpty { "…" }
        holder.tvSource.text  = when (cmd.source) {
            Command.Source.VOICE      -> "🎙 Voice"
            Command.Source.BUTTON     -> "🔘 Button"
            Command.Source.TEXT_INPUT -> "⌨ Typed"
        }

        val ctx = holder.itemView.context
        holder.tvReply.setTextColor(
            if (cmd.success) ContextCompat.getColor(ctx, R.color.jarvis_cyan)
            else             ContextCompat.getColor(ctx, R.color.jarvis_red)
        )
    }

    class DiffCallback : DiffUtil.ItemCallback<Command>() {
        override fun areItemsTheSame(a: Command, b: Command) = a.id == b.id
        override fun areContentsTheSame(a: Command, b: Command) = a == b
    }
}