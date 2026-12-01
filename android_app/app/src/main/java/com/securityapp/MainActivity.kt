package com.securityapp

import android.content.Context
import android.content.Intent
import android.graphics.BitmapFactory
import android.os.Bundle
import android.util.Log
import android.view.View
import android.widget.ImageView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import androidx.lifecycle.lifecycleScope
import com.example.securityapp.R
import com.google.android.material.button.MaterialButton
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.*
import okhttp3.RequestBody.Companion.toRequestBody
import okio.ByteString
import java.io.IOException
import java.util.concurrent.TimeUnit

private val Context.dataStore: DataStore<Preferences> by preferencesDataStore(name = "settings")
private val PI_HOST = stringPreferencesKey("pi_host")
private val API_KEY = stringPreferencesKey("api_key")

class MainActivity : AppCompatActivity() {
    private lateinit var inputLayoutPiHost: TextInputLayout
    private lateinit var inputLayoutApiKey: TextInputLayout
    private lateinit var editPiHost: TextInputEditText
    private lateinit var editApiKey: TextInputEditText
    private lateinit var buttonConnect: MaterialButton
    private lateinit var buttonDisconnect: MaterialButton
    private lateinit var buttonToggleCamera: MaterialButton
    private lateinit var buttonToggleRecording: MaterialButton
    private lateinit var buttonViewRecordings: MaterialButton
    private lateinit var textTemperature: TextView
    private lateinit var textRecordingStatus: TextView
    private lateinit var textMotion: TextView
    private lateinit var imageVideo: ImageView

    private val client = OkHttpClient.Builder()
        .readTimeout(30, TimeUnit.SECONDS)
        .build()

    private var apiKey: String = ""
    private var piHost: String = ""
    private var isCameraOn: Boolean = true
    private var isRecordingActive: Boolean = false
    private var isRecordingDisabled: Boolean = false
    private var isRecordingPaused: Boolean = false
    private var isStreaming: Boolean = false
    private var pollJob: Job? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        inputLayoutPiHost = findViewById(R.id.inputLayoutPiHost)
        inputLayoutApiKey = findViewById(R.id.inputLayoutApiKey)
        editPiHost = findViewById(R.id.editPiHost)
        editApiKey = findViewById(R.id.editApiKey)
        buttonConnect = findViewById(R.id.buttonConnect)
        buttonDisconnect = findViewById(R.id.buttonDisconnect)
        buttonToggleCamera = findViewById(R.id.buttonToggleCamera)
        buttonToggleRecording = findViewById(R.id.buttonToggleRecording)
        buttonViewRecordings = findViewById(R.id.buttonViewRecordings)
        textTemperature = findViewById(R.id.textTemperature)
        textRecordingStatus = findViewById(R.id.textRecordingStatus)
        textMotion = findViewById(R.id.textMotion)
        imageVideo = findViewById(R.id.imageVideo)

        // Load saved credentials
        lifecycleScope.launch {
            val preferences = dataStore.data.first()
            editPiHost.setText(preferences[PI_HOST] ?: "")
            editApiKey.setText(preferences[API_KEY] ?: "")
        }

        buttonConnect.setOnClickListener {
            piHost = editPiHost.text.toString().trim()
            apiKey = editApiKey.text.toString().trim()
            if (piHost.isNotEmpty() && apiKey.isNotEmpty()) {
                // Save credentials to DataStore
                lifecycleScope.launch {
                    dataStore.edit { settings ->
                        settings[PI_HOST] = piHost
                        settings[API_KEY] = apiKey
                    }
                }
                fetchTemperature()
                fetchMotion()
                fetchStatus()
            }
        }

        buttonDisconnect.setOnClickListener {
            disconnect()
        }

        buttonToggleCamera.setOnClickListener {
            toggleCamera()
        }

        buttonToggleRecording.setOnClickListener {
            toggleRecording()
        }

        buttonViewRecordings.setOnClickListener {
            openRecordingsScreen()
        }

        imageVideo.setOnClickListener {
            imageVideo.rotation = (imageVideo.rotation + 90f) % 360f
        }
    }

    private fun disconnect() {
        stopPolling()
        isStreaming = false
        runOnUiThread {
            inputLayoutPiHost.visibility = View.VISIBLE
            inputLayoutApiKey.visibility = View.VISIBLE
            buttonConnect.visibility = View.VISIBLE
            buttonDisconnect.visibility = View.GONE
            buttonToggleCamera.visibility = View.GONE
            buttonToggleRecording.visibility = View.GONE
            buttonViewRecordings.visibility = View.GONE
            textTemperature.visibility = View.GONE
            textRecordingStatus.visibility = View.GONE
            textMotion.visibility = View.GONE
            imageVideo.setImageBitmap(null)
            imageVideo.rotation = 0f
            imageVideo.visibility = View.GONE
            textTemperature.text = getString(R.string.temperature_format, "--", "--")
            textMotion.text = getString(R.string.motion_format, "unknown")
            textRecordingStatus.text = ""
        }
    }

    private fun toggleCamera() {
        val action = if (isCameraOn) "stop" else "start"
        val url = "http://$piHost:5000/camera/$action"

        val request = Request.Builder()
            .url(url)
            .post(ByteArray(0).toRequestBody(null))
            .addHeader("X-API-KEY", apiKey)
            .build()

        client.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                Log.e("MainActivity", "Camera $action request failed", e)
            }

            override fun onResponse(call: Call, response: Response) {
                if (response.isSuccessful) {
                    isCameraOn = !isCameraOn
                    runOnUiThread {
                        buttonToggleCamera.text = if (isCameraOn) getString(R.string.camera_on) else getString(R.string.camera_off)
                    }
                    if (isCameraOn) {
                        startVideoStream()
                    } else {
                        isStreaming = false
                    }
                }
                response.close()
            }
        })
    }

    private fun fetchTemperature() {
        val url = "http://$piHost:5000/temperature"
        val request = Request.Builder()
            .url(url)
            .addHeader("X-API-KEY", apiKey)
            .build()

        client.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                Log.e("MainActivity", "Temperature request failed", e)
                runOnUiThread {
                    Toast.makeText(this@MainActivity, "Connection failed: ${e.message}", Toast.LENGTH_SHORT).show()
                }
            }

            override fun onResponse(call: Call, response: Response) {
                if (response.isSuccessful) {
                    response.body?.string()?.let { body ->
                        val temperature = JsonUtils.getValueFromJson(body, "temperature_f")
                        val humidity = JsonUtils.getValueFromJson(body, "humidity")
                        runOnUiThread {
                            textTemperature.text = getString(R.string.temperature_format, temperature, humidity)
                            textTemperature.visibility = View.VISIBLE
                            textMotion.visibility = View.VISIBLE
                            // Hide connection UI on success
                            inputLayoutPiHost.visibility = View.GONE
                            inputLayoutApiKey.visibility = View.GONE
                            buttonConnect.visibility = View.GONE
                            buttonDisconnect.visibility = View.VISIBLE
                            buttonToggleCamera.visibility = View.VISIBLE
                            buttonToggleRecording.visibility = View.VISIBLE
                            buttonViewRecordings.visibility = View.VISIBLE
                            imageVideo.visibility = View.VISIBLE
                            startPolling()
                        }
                    }
                } else {
                    runOnUiThread {
                        Toast.makeText(this@MainActivity, "Connection failed: ${response.code}", Toast.LENGTH_SHORT).show()
                    }
                }
                response.close()
            }
        })
    }

    private fun openRecordingsScreen() {
        val intent = Intent(this, RecordingsActivity::class.java).apply {
            putExtra("piHost", piHost)
            putExtra("apiKey", apiKey)
        }
        startActivity(intent)
    }

    private fun fetchMotion() {
        val url = "http://$piHost:5000/motion"
        val request = Request.Builder()
            .url(url)
            .addHeader("X-API-KEY", apiKey)
            .build()

        client.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                Log.e("MainActivity", "Motion request failed", e)
            }

            override fun onResponse(call: Call, response: Response) {
                if (response.isSuccessful) {
                    response.body?.string()?.let { body ->
                        val motionDetect = JsonUtils.getValueFromJson(body, "motion_detected")
                        val motionDisplay = when (motionDetect?.lowercase()) {
                            "true" -> getString(R.string.motion_active)
                            "false" -> getString(R.string.motion_inactive)
                            else -> motionDetect ?: "unknown"
                        }
                        runOnUiThread {
                            textMotion.text = getString(R.string.motion_format, motionDisplay)
                        }
                    }
                }
                response.close()
            }
        })
    }

    private fun fetchStatus() {
        val url = "http://$piHost:5000/status"
        val request = Request.Builder()
            .url(url)
            .addHeader("X-API-KEY", apiKey)
            .build()

        client.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                Log.e("MainActivity", "Status request failed", e)
                runOnUiThread {
                    textRecordingStatus.visibility = View.GONE
                }
            }

            override fun onResponse(call: Call, response: Response) {
                if (response.isSuccessful) {
                    response.body?.string()?.let { body ->
                        val cameraEnabledStr = JsonUtils.getValueFromJson(body, "camera_enabled")
                        val recordingActiveStr = JsonUtils.getValueFromJson(body, "recording_active")
                        val recordingDisabledStr = JsonUtils.getValueFromJson(body, "recording_disabled")
                        val recordingPausedStr = JsonUtils.getValueFromJson(body, "recording_paused")

                        isCameraOn = cameraEnabledStr == "true"
                        isRecordingActive = recordingActiveStr == "true"
                        isRecordingDisabled = recordingDisabledStr == "true"
                        isRecordingPaused = recordingPausedStr == "true" || isRecordingDisabled

                        runOnUiThread {
                            buttonToggleCamera.text = if (isCameraOn) getString(R.string.camera_on) else getString(R.string.camera_off)
                            buttonToggleRecording.text = if (isRecordingPaused) getString(R.string.recording_turn_on) else getString(R.string.recording_turn_off)
                            textRecordingStatus.text = if (isRecordingActive) getString(R.string.recording_active_status) else getString(R.string.recording_inactive_status)
                            textRecordingStatus.visibility = View.VISIBLE
                        }
                        if (isCameraOn) {
                            startVideoStream()
                        }
                    }
                } else {
                    runOnUiThread {
                        textRecordingStatus.visibility = View.GONE
                    }
                }
                response.close()
            }
        })
    }

    private fun toggleRecording() {
        val action = if (isRecordingPaused) "enable" else "disable"
        val url = "http://$piHost:5000/recording/$action"

        val request = Request.Builder()
            .url(url)
            .post(ByteArray(0).toRequestBody(null))
            .addHeader("X-API-KEY", apiKey)
            .build()

        client.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                Log.e("MainActivity", "Recording $action request failed", e)
            }

            override fun onResponse(call: Call, response: Response) {
                if (response.isSuccessful) {
                    fetchStatus()
                }
                response.close()
            }
        })
    }

    private fun startPolling() {
        pollJob?.cancel()
        pollJob = lifecycleScope.launch {
            while (isActive) {
                delay(3000)
                if (piHost.isNotEmpty() && apiKey.isNotEmpty()) {
                    fetchStatus()
                    fetchMotion()
                }
            }
        }
    }

    private fun stopPolling() {
        pollJob?.cancel()
        pollJob = null
    }

    private fun startVideoStream() {
        if (isStreaming) return
        isStreaming = true
        val url = "http://$piHost:5000/video_feed"
        val request = Request.Builder()
            .url(url)
            .addHeader("X-API-KEY", apiKey)
            .build()

        client.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                Log.e("MainActivity", "Video stream failed", e)
                isStreaming = false
            }

            override fun onResponse(call: Call, response: Response) {
                if (!response.isSuccessful) {
                    isStreaming = false
                    response.close()
                    return
                }
                val source = response.body?.source() ?: run {
                    isStreaming = false
                    return
                }

                // JPEG Magic bytes: Start of Image (SOI) and End of Image (EOI)
                val soi = ByteString.of(0xFF.toByte(), 0xD8.toByte())
                val eoi = ByteString.of(0xFF.toByte(), 0xD9.toByte())

                try {
                    while (isStreaming && !source.exhausted()) {
                        // 1. Skip any text headers (Content-Type, Content-Length) and find the JPEG start
                        val soiIndex = source.indexOf(soi)
                        if (soiIndex == -1L) break // Stream ended or no more frames
                        source.skip(soiIndex) // Jump directly to the start of the JPEG image

                        // 2. Find where this JPEG ends
                        val eoiIndex = source.indexOf(eoi)
                        if (eoiIndex == -1L) break // Incomplete frame at the end of the stream

                        // The length of the frame is the distance to EOI plus the 2 bytes of the EOI marker itself
                        val frameLength = eoiIndex + 2

                        // 3. Read the exact frame bytes safely into a byte array
                        val jpegBytes = source.readByteArray(frameLength)

                        // 4. Decode the raw bytes (this will now succeed!)
                        val bitmap = BitmapFactory.decodeByteArray(jpegBytes, 0, jpegBytes.size)

                        if (bitmap != null) {
                            runOnUiThread {
                                imageVideo.setImageBitmap(bitmap)
                            }
                        }
                    }
                } catch (e: Exception) {
                    Log.e("MainActivity", "Video parsing failed", e)
                } finally {
                    isStreaming = false
                    response.close()
                }
            }

        })
    }
}
