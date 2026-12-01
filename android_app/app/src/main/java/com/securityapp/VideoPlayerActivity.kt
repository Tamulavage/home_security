package com.securityapp

import android.content.Intent
import android.graphics.SurfaceTexture
import android.net.Uri
import android.os.Bundle
import android.util.Log
import android.view.Surface
import android.view.TextureView
import android.view.View
import android.view.ViewTreeObserver
import android.widget.FrameLayout
import android.widget.ProgressBar
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import com.example.securityapp.R
import com.google.android.material.appbar.MaterialToolbar
import com.google.android.material.button.MaterialButton
import com.google.android.material.floatingactionbutton.FloatingActionButton
import okhttp3.*
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.util.concurrent.TimeUnit

class VideoPlayerActivity : AppCompatActivity(), TextureView.SurfaceTextureListener {

    private lateinit var toolbar: MaterialToolbar
    private lateinit var videoContainer: FrameLayout
    private lateinit var textureView: TextureView
    private lateinit var progressBar: ProgressBar
    private lateinit var buttonPlayPause: FloatingActionButton
    private lateinit var buttonRotate: MaterialButton
    private lateinit var buttonExternalPlayer: MaterialButton

    private val client = OkHttpClient.Builder()
        .readTimeout(60, TimeUnit.SECONDS)
        .build()

    private var localVideoFile: File? = null
    private var player: H264Player? = null
    private var currentSurfaceTexture: SurfaceTexture? = null

    private var videoWidth = 1920
    private var videoHeight = 1080
    private var currentRotation = 90f // Default rotate 90 degrees

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_video_player)

        toolbar = findViewById(R.id.toolbar)
        videoContainer = findViewById(R.id.videoContainer)
        textureView = findViewById(R.id.textureView)
        progressBar = findViewById(R.id.progressBar)
        buttonPlayPause = findViewById(R.id.buttonPlayPause)
        buttonRotate = findViewById(R.id.buttonRotate)
        buttonExternalPlayer = findViewById(R.id.buttonExternalPlayer)

        val filename = intent.getStringExtra("filename") ?: ""
        val piHost = intent.getStringExtra("piHost") ?: ""
        val apiKey = intent.getStringExtra("apiKey") ?: ""

        toolbar.title = filename
        toolbar.setNavigationOnClickListener { finish() }

        textureView.surfaceTextureListener = this
        textureView.setOnClickListener {
            rotateVideo()
        }

        buttonPlayPause.setOnClickListener {
            player?.togglePlayPause()
        }

        buttonRotate.setOnClickListener {
            rotateVideo()
        }

        buttonExternalPlayer.setOnClickListener {
            openInExternalPlayer()
        }

        videoContainer.viewTreeObserver.addOnGlobalLayoutListener(object : ViewTreeObserver.OnGlobalLayoutListener {
            override fun onGlobalLayout() {
                videoContainer.viewTreeObserver.removeOnGlobalLayoutListener(this)
                updateTextureLayout()
            }
        })

        if (filename.isNotEmpty() && piHost.isNotEmpty() && apiKey.isNotEmpty()) {
            downloadVideo(piHost, apiKey, filename)
        } else {
            Toast.makeText(this, "Invalid video parameters", Toast.LENGTH_SHORT).show()
            finish()
        }
    }

    private fun rotateVideo() {
        currentRotation = (currentRotation + 90f) % 360f
        updateTextureLayout()
    }

    private fun updateTextureLayout() {
        val containerWidth = videoContainer.width
        val containerHeight = videoContainer.height
        if (containerWidth <= 0 || containerHeight <= 0) return

        val isRotated90or270 = ((currentRotation.toInt() / 90) % 2 != 0)
        val rawWidth = if (videoWidth > 0) videoWidth else 1920
        val rawHeight = if (videoHeight > 0) videoHeight else 1080

        val effWidth = if (isRotated90or270) rawHeight else rawWidth
        val effHeight = if (isRotated90or270) rawWidth else rawHeight

        val videoAspect = effWidth.toDouble() / effHeight.toDouble()
        val containerAspect = containerWidth.toDouble() / containerHeight.toDouble()

        val fitWidth: Int
        val fitHeight: Int

        if (containerAspect > videoAspect) {
            fitHeight = containerHeight
            fitWidth = (containerHeight * videoAspect).toInt()
        } else {
            fitWidth = containerWidth
            fitHeight = (containerWidth / videoAspect).toInt()
        }

        val lp = textureView.layoutParams
        if (isRotated90or270) {
            lp.width = fitHeight
            lp.height = fitWidth
        } else {
            lp.width = fitWidth
            lp.height = fitHeight
        }
        textureView.layoutParams = lp
        textureView.rotation = currentRotation
        textureView.requestLayout()
    }

    private fun downloadVideo(piHost: String, apiKey: String, filename: String) {
        progressBar.visibility = View.VISIBLE
        val url = "http://$piHost:5000/recordings/$filename"

        val request = Request.Builder()
            .url(url)
            .addHeader("X-API-KEY", apiKey)
            .build()

        client.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                Log.e("VideoPlayerActivity", "Failed to download video", e)
                runOnUiThread {
                    progressBar.visibility = View.GONE
                    Toast.makeText(this@VideoPlayerActivity, "Failed to load video: ${e.message}", Toast.LENGTH_SHORT).show()
                }
            }

            override fun onResponse(call: Call, response: Response) {
                if (response.isSuccessful) {
                    val body = response.body
                    if (body != null) {
                        try {
                            val localFile = File(cacheDir, filename)
                            val inputStream = body.byteStream()
                            val outputStream = FileOutputStream(localFile)
                            val buffer = ByteArray(8192)
                            var bytesRead: Int
                            while (inputStream.read(buffer).also { bytesRead = it } != -1) {
                                outputStream.write(buffer, 0, bytesRead)
                            }
                            outputStream.flush()
                            outputStream.close()
                            inputStream.close()

                            localVideoFile = localFile

                            runOnUiThread {
                                progressBar.visibility = View.GONE
                                buttonRotate.visibility = View.VISIBLE
                                buttonExternalPlayer.visibility = View.VISIBLE
                                tryStartPlayback()
                            }
                        } catch (e: Exception) {
                            Log.e("VideoPlayerActivity", "Error saving video file", e)
                            runOnUiThread {
                                progressBar.visibility = View.GONE
                                Toast.makeText(this@VideoPlayerActivity, "Error saving video: ${e.message}", Toast.LENGTH_SHORT).show()
                            }
                        }
                    }
                } else {
                    runOnUiThread {
                        progressBar.visibility = View.GONE
                        Toast.makeText(this@VideoPlayerActivity, "Server returned: ${response.code}", Toast.LENGTH_SHORT).show()
                    }
                }
                response.close()
            }
        })
    }

    private fun tryStartPlayback() {
        val file = localVideoFile ?: return
        val st = currentSurfaceTexture ?: return

        player?.stop()
        val surface = Surface(st)

        player = H264Player(
            surface = surface,
            videoFile = file,
            onVideoSizeChanged = { width, height ->
                runOnUiThread {
                    videoWidth = width
                    videoHeight = height
                    updateTextureLayout()
                }
            },
            onPlaybackStateChanged = { isPlaying, isEnded ->
                runOnUiThread {
                    buttonPlayPause.visibility = View.VISIBLE
                    if (isEnded) {
                        buttonPlayPause.setImageResource(android.R.drawable.ic_media_play)
                    } else if (isPlaying) {
                        buttonPlayPause.setImageResource(android.R.drawable.ic_media_pause)
                    } else {
                        buttonPlayPause.setImageResource(android.R.drawable.ic_media_play)
                    }
                }
            },
            onError = { errorMsg ->
                runOnUiThread {
                    buttonPlayPause.visibility = View.GONE
                    Toast.makeText(this, errorMsg, Toast.LENGTH_LONG).show()
                }
            }
        ).also { it.start() }
    }

    private fun openInExternalPlayer() {
        val file = localVideoFile ?: return
        try {
            val contentUri: Uri = FileProvider.getUriForFile(
                this,
                "$packageName.fileprovider",
                file
            )
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(contentUri, "video/*")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            startActivity(Intent.createChooser(intent, "Play video with"))
        } catch (e: Exception) {
            Log.e("VideoPlayerActivity", "Could not open external player", e)
            Toast.makeText(this, "No compatible external app found", Toast.LENGTH_SHORT).show()
        }
    }

    override fun onSurfaceTextureAvailable(surface: SurfaceTexture, width: Int, height: Int) {
        currentSurfaceTexture = surface
        updateTextureLayout()
        tryStartPlayback()
    }

    override fun onSurfaceTextureSizeChanged(surface: SurfaceTexture, width: Int, height: Int) {
        updateTextureLayout()
    }

    override fun onSurfaceTextureDestroyed(surface: SurfaceTexture): Boolean {
        currentSurfaceTexture = null
        player?.stop()
        player = null
        return true
    }

    override fun onSurfaceTextureUpdated(surface: SurfaceTexture) {}

    override fun onPause() {
        super.onPause()
        player?.stop()
    }

    override fun onDestroy() {
        super.onDestroy()
        player?.stop()
        player = null
        localVideoFile?.delete()
    }
}
