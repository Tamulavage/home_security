package com.securityapp

import android.content.Intent
import android.os.Bundle
import android.util.Log
import android.view.View
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.example.securityapp.R
import com.google.android.material.appbar.MaterialToolbar
import okhttp3.*
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

class RecordingsActivity : AppCompatActivity() {

    private lateinit var toolbar: MaterialToolbar
    private lateinit var recyclerRecordings: RecyclerView
    private lateinit var progressBar: ProgressBar
    private lateinit var textEmpty: TextView

    private lateinit var adapter: RecordingsAdapter
    private val recordingsList = mutableListOf<RecordingItem>()

    private val client = OkHttpClient.Builder()
        .readTimeout(30, TimeUnit.SECONDS)
        .build()

    private var piHost: String = ""
    private var apiKey: String = ""

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_recordings)

        toolbar = findViewById(R.id.toolbar)
        recyclerRecordings = findViewById(R.id.recyclerRecordings)
        progressBar = findViewById(R.id.progressBar)
        textEmpty = findViewById(R.id.textEmpty)

        piHost = intent.getStringExtra("piHost") ?: ""
        apiKey = intent.getStringExtra("apiKey") ?: ""

        toolbar.setNavigationOnClickListener { finish() }

        adapter = RecordingsAdapter(
            items = recordingsList,
            onPlayClick = { item -> playVideo(item) },
            onDeleteClick = { item -> confirmDeleteVideo(item) }
        )

        recyclerRecordings.layoutManager = LinearLayoutManager(this)
        recyclerRecordings.adapter = adapter

        fetchRecordings()
    }

    private fun fetchRecordings() {
        if (piHost.isEmpty() || apiKey.isEmpty()) {
            Toast.makeText(this, "Missing host or API key", Toast.LENGTH_SHORT).show()
            finish()
            return
        }

        progressBar.visibility = View.VISIBLE
        textEmpty.visibility = View.GONE

        val url = "http://$piHost:5000/recordings"
        val request = Request.Builder()
            .url(url)
            .addHeader("X-API-KEY", apiKey)
            .build()

        client.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                Log.e("RecordingsActivity", "Failed to fetch recordings", e)
                runOnUiThread {
                    progressBar.visibility = View.GONE
                    Toast.makeText(this@RecordingsActivity, getString(R.string.failed_to_load_recordings), Toast.LENGTH_SHORT).show()
                }
            }

            override fun onResponse(call: Call, response: Response) {
                if (response.isSuccessful) {
                    val bodyString = response.body?.string() ?: ""
                    val items = parseRecordingsJson(bodyString)
                    runOnUiThread {
                        progressBar.visibility = View.GONE
                        recordingsList.clear()
                        recordingsList.addAll(items)
                        adapter.updateItems(recordingsList)
                        textEmpty.visibility = if (recordingsList.isEmpty()) View.VISIBLE else View.GONE
                    }
                } else {
                    runOnUiThread {
                        progressBar.visibility = View.GONE
                        Toast.makeText(this@RecordingsActivity, getString(R.string.failed_to_load_recordings), Toast.LENGTH_SHORT).show()
                    }
                }
                response.close()
            }
        })
    }

    private fun parseRecordingsJson(jsonString: String): List<RecordingItem> {
        val result = mutableListOf<RecordingItem>()
        try {
            val jsonObject = JSONObject(jsonString)
            val jsonArray = jsonObject.optJSONArray("recordings") ?: return result
            for (i in 0 until jsonArray.length()) {
                val itemObj = jsonArray.getJSONObject(i)
                val filename = itemObj.optString("filename", "")
                val sizeBytes = itemObj.optLong("size_bytes", 0L)
                val modifiedAt = itemObj.optString("modified_at", "")
                val url = itemObj.optString("url", "")
                if (filename.isNotEmpty()) {
                    result.add(RecordingItem(filename, sizeBytes, modifiedAt, url))
                }
            }
        } catch (e: Exception) {
            Log.e("RecordingsActivity", "Error parsing recordings JSON", e)
        }
        return result
    }

    private fun playVideo(item: RecordingItem) {
        val intent = Intent(this, VideoPlayerActivity::class.java).apply {
            putExtra("piHost", piHost)
            putExtra("apiKey", apiKey)
            putExtra("filename", item.filename)
        }
        startActivity(intent)
    }

    private fun confirmDeleteVideo(item: RecordingItem) {
        AlertDialog.Builder(this)
            .setTitle(R.string.delete_recording_title)
            .setMessage(R.string.delete_recording_confirm)
            .setPositiveButton(R.string.delete_video) { _, _ -> deleteVideo(item) }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    private fun deleteVideo(item: RecordingItem) {
        val url = "http://$piHost:5000/recordings/${item.filename}"
        val request = Request.Builder()
            .url(url)
            .delete()
            .addHeader("X-API-KEY", apiKey)
            .build()

        client.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                Log.e("RecordingsActivity", "Failed to delete recording", e)
                runOnUiThread {
                    Toast.makeText(this@RecordingsActivity, getString(R.string.failed_to_delete_recording), Toast.LENGTH_SHORT).show()
                }
            }

            override fun onResponse(call: Call, response: Response) {
                if (response.isSuccessful) {
                    runOnUiThread {
                        Toast.makeText(this@RecordingsActivity, getString(R.string.recording_deleted), Toast.LENGTH_SHORT).show()
                        recordingsList.remove(item)
                        adapter.updateItems(recordingsList)
                        textEmpty.visibility = if (recordingsList.isEmpty()) View.VISIBLE else View.GONE
                    }
                } else {
                    runOnUiThread {
                        Toast.makeText(this@RecordingsActivity, getString(R.string.failed_to_delete_recording), Toast.LENGTH_SHORT).show()
                    }
                }
                response.close()
            }
        })
    }
}
