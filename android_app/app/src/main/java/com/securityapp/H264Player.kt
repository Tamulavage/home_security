package com.securityapp

import android.media.MediaCodec
import android.media.MediaFormat
import android.util.Log
import android.view.Surface
import java.io.File
import java.nio.ByteBuffer

class H264Player(
    private val surface: Surface,
    private val videoFile: File,
    private val onVideoSizeChanged: (width: Int, height: Int) -> Unit,
    private val onPlaybackStateChanged: (isPlaying: Boolean, isEnded: Boolean) -> Unit,
    private val onError: (String) -> Unit
) {
    @Volatile
    private var isRunning = false

    @Volatile
    private var isPaused = false

    private var playerThread: Thread? = null

    fun start() {
        if (isRunning) return
        isRunning = true
        isPaused = false
        playerThread = Thread { runPlayback() }.apply { start() }
    }

    fun togglePlayPause() {
        if (!isRunning) {
            start()
            return
        }
        isPaused = !isPaused
        onPlaybackStateChanged(!isPaused, false)
    }

    fun stop() {
        isRunning = false
        isPaused = false
        playerThread?.interrupt()
        playerThread = null
    }

    private data class NalUnit(val type: Int, val data: ByteArray)

    private fun ensure4ByteStartCode(data: ByteArray): ByteArray {
        if (data.size >= 4 && data[0] == 0.toByte() && data[1] == 0.toByte() && data[2] == 0.toByte() && data[3] == 1.toByte()) {
            return data
        }
        if (data.size >= 3 && data[0] == 0.toByte() && data[1] == 0.toByte() && data[2] == 1.toByte()) {
            val newData = ByteArray(data.size + 1)
            newData[0] = 0.toByte()
            System.arraycopy(data, 0, newData, 1, data.size)
            return newData
        }
        return data
    }

    private fun runPlayback() {
        var codec: MediaCodec? = null
        try {
            val bytes = videoFile.readBytes()
            val nalUnits = findNalUnits(bytes)
            if (nalUnits.isEmpty()) {
                onError("No video data found in file")
                return
            }

            var sps: ByteArray? = null
            var pps: ByteArray? = null

            for (nal in nalUnits) {
                if (nal.type == 7 && sps == null) {
                    sps = ensure4ByteStartCode(nal.data)
                } else if (nal.type == 8 && pps == null) {
                    pps = ensure4ByteStartCode(nal.data)
                }
            }

            if (sps == null || pps == null) {
                Log.w("H264Player", "SPS or PPS missing in NAL units")
                val fallbackSps = nalUnits.firstOrNull { it.type == 7 }?.data ?: nalUnits.first().data
                val fallbackPps = nalUnits.firstOrNull { it.type == 8 }?.data ?: nalUnits.first().data
                sps = ensure4ByteStartCode(fallbackSps)
                pps = ensure4ByteStartCode(fallbackPps)
            }

            var videoWidth = 1920
            var videoHeight = 1080
            val spsDimensions = H264SpsParser.parseSps(sps)
            if (spsDimensions != null) {
                videoWidth = spsDimensions.width
                videoHeight = spsDimensions.height
            }
            onVideoSizeChanged(videoWidth, videoHeight)

            val format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, videoWidth, videoHeight)
            format.setByteBuffer("csd-0", ByteBuffer.wrap(sps))
            format.setByteBuffer("csd-1", ByteBuffer.wrap(pps))

            codec = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
            codec.configure(format, surface, null, 0)
            codec.start()

            onPlaybackStateChanged(true, false)

            val info = MediaCodec.BufferInfo()
            var presentationTimeUs = 0L

            for (nal in nalUnits) {
                if (!isRunning) break

                // Skip SPS (7) and PPS (8) during frame playback as they are in csd-0 and csd-1
                if (nal.type == 7 || nal.type == 8) continue

                while (isPaused && isRunning) {
                    Thread.sleep(100)
                }
                if (!isRunning) break

                val nalData = ensure4ByteStartCode(nal.data)
                val flags = if (nal.type == 5) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0

                var fed = false
                while (!fed && isRunning) {
                    val inIndex = codec.dequeueInputBuffer(10000)
                    if (inIndex >= 0) {
                        val inputBuffer = codec.getInputBuffer(inIndex)
                        if (inputBuffer != null) {
                            inputBuffer.clear()
                            inputBuffer.put(nalData)
                            codec.queueInputBuffer(inIndex, 0, nalData.size, presentationTimeUs, flags)
                            presentationTimeUs += 33333L // ~30 fps
                            fed = true
                        }
                    } else {
                        drainOutputBuffer(codec, info)
                    }
                }

                drainOutputBuffer(codec, info)
                Thread.sleep(33)
            }

            if (isRunning) {
                for (k in 0..10) {
                    drainOutputBuffer(codec, info)
                    Thread.sleep(10)
                }
            }

            try {
                codec.stop()
                codec.release()
            } catch (_: Exception) {}
            codec = null

            if (isRunning) {
                isRunning = false
                onPlaybackStateChanged(false, true)
            }
        } catch (e: Exception) {
            Log.e("H264Player", "Playback error", e)
            try {
                codec?.stop()
                codec?.release()
            } catch (_: Exception) {}
            onError("Playback error: ${e.localizedMessage ?: e.message}")
        }
    }

    private fun drainOutputBuffer(codec: MediaCodec, info: MediaCodec.BufferInfo) {
        var outIndex = codec.dequeueOutputBuffer(info, 0)
        while (outIndex >= 0) {
            codec.releaseOutputBuffer(outIndex, true)
            outIndex = codec.dequeueOutputBuffer(info, 0)
        }
    }

    private fun findNalUnits(data: ByteArray): List<NalUnit> {
        val list = mutableListOf<NalUnit>()
        val offsets = mutableListOf<Int>()

        var i = 0
        while (i < data.size - 3) {
            if (data[i] == 0.toByte() && data[i + 1] == 0.toByte() && data[i + 2] == 0.toByte() && data[i + 3] == 1.toByte()) {
                offsets.add(i)
                i += 4
            } else if (data[i] == 0.toByte() && data[i + 1] == 0.toByte() && data[i + 2] == 1.toByte()) {
                offsets.add(i)
                i += 3
            } else {
                i++
            }
        }

        for (idx in 0 until offsets.size) {
            val start = offsets[idx]
            val end = if (idx + 1 < offsets.size) offsets[idx + 1] else data.size
            val nalData = data.copyOfRange(start, end)

            val headerLen = if (data[start + 2] == 1.toByte()) 3 else 4
            if (nalData.size > headerLen) {
                val nalType = (nalData[headerLen].toInt() and 0x1F)
                list.add(NalUnit(nalType, nalData))
            }
        }
        return list
    }
}
