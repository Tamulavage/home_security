package com.securityapp

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.example.securityapp.R
import com.google.android.material.button.MaterialButton
import java.util.Locale

class RecordingsAdapter(
    private var items: List<RecordingItem>,
    private val onPlayClick: (RecordingItem) -> Unit,
    private val onDeleteClick: (RecordingItem) -> Unit
) : RecyclerView.Adapter<RecordingsAdapter.ViewHolder>() {

    class ViewHolder(view: View) : RecyclerView.ViewHolder(view) {
        val textFilename: TextView = view.findViewById(R.id.textFilename)
        val textDetails: TextView = view.findViewById(R.id.textDetails)
        val buttonPlay: MaterialButton = view.findViewById(R.id.buttonPlay)
        val buttonDelete: MaterialButton = view.findViewById(R.id.buttonDelete)
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): ViewHolder {
        val view = LayoutInflater.from(parent.context)
            .inflate(R.layout.item_recording, parent, false)
        return ViewHolder(view)
    }

    override fun onBindViewHolder(holder: ViewHolder, position: Int) {
        val item = items[position]
        holder.textFilename.text = item.filename
        
        val sizeKb = item.sizeBytes / 1024.0
        val sizeMb = sizeKb / 1024.0
        val sizeFormatted = if (sizeMb >= 1.0) {
            String.format(Locale.US, "%.1f MB", sizeMb)
        } else {
            String.format(Locale.US, "%.1f KB", sizeKb)
        }

        // Clean modified date format if ISO format
        val dateFormatted = item.modifiedAt.replace("T", " ").take(19)
        holder.textDetails.text = "$sizeFormatted  •  $dateFormatted"

        holder.buttonPlay.setOnClickListener { onPlayClick(item) }
        holder.buttonDelete.setOnClickListener { onDeleteClick(item) }
    }

    override fun getItemCount(): Int = items.size

    fun updateItems(newItems: List<RecordingItem>) {
        items = newItems
        notifyDataSetChanged()
    }
}
