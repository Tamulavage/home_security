package com.securityapp

import android.util.Log

object H264SpsParser {
    data class Dimensions(val width: Int, val height: Int)

    fun parseSps(spsNal: ByteArray): Dimensions? {
        try {
            var offset = 0
            if (spsNal.size >= 4 && spsNal[0] == 0.toByte() && spsNal[1] == 0.toByte()) {
                offset = if (spsNal[2] == 1.toByte()) 3 else 4
            }
            if (offset >= spsNal.size) return null
            offset += 1 // NAL header byte

            val reader = BitReader(spsNal, offset)
            val profileIdc = reader.readBits(8)
            reader.readBits(8) // constraintSetFlags
            reader.readBits(8) // levelIdc
            reader.readUe() // seqParameterSetId

            if (profileIdc == 100 || profileIdc == 110 || profileIdc == 122 ||
                profileIdc == 244 || profileIdc == 44 || profileIdc == 83 ||
                profileIdc == 86 || profileIdc == 118 || profileIdc == 128 ||
                profileIdc == 138 || profileIdc == 139 || profileIdc == 134 || profileIdc == 135) {
                val chromaFormatIdc = reader.readUe()
                if (chromaFormatIdc == 3) {
                    reader.readBits(1)
                }
                reader.readUe() // bit_depth_luma_minus8
                reader.readUe() // bit_depth_chroma_minus8
                reader.readBits(1) // qpprime_y_zero_transform_bypass_flag
                val seqScalingMatrixPresentFlag = reader.readBits(1)
                if (seqScalingMatrixPresentFlag == 1) {
                    val limit = if (chromaFormatIdc != 3) 8 else 12
                    for (i in 0 until limit) {
                        val seqScalingListPresentFlag = reader.readBits(1)
                        if (seqScalingListPresentFlag == 1) {
                            val size = if (i < 6) 16 else 64
                            var lastScale = 8
                            var nextScale = 8
                            for (j in 0 until size) {
                                if (nextScale != 0) {
                                    val deltaScale = reader.readSe()
                                    nextScale = (lastScale + deltaScale + 256) % 256
                                }
                                lastScale = if (nextScale == 0) lastScale else nextScale
                            }
                        }
                    }
                }
            }

            reader.readUe() // log2_max_frame_num_minus4
            val picOrderCntType = reader.readUe()
            if (picOrderCntType == 0) {
                reader.readUe() // log2_max_pic_order_cnt_lsb_minus4
            } else if (picOrderCntType == 1) {
                reader.readBits(1)
                reader.readSe()
                reader.readSe()
                val numRefFramesInPicOrderCntCycle = reader.readUe()
                for (i in 0 until numRefFramesInPicOrderCntCycle) {
                    reader.readSe()
                }
            }
            reader.readUe() // max_num_ref_frames
            reader.readBits(1) // gaps_in_frame_num_value_allowed_flag

            val picWidthInMbsMinus1 = reader.readUe()
            val picHeightInMapUnitsMinus1 = reader.readUe()
            val frameMbsOnlyFlag = reader.readBits(1)
            if (frameMbsOnlyFlag == 0) {
                reader.readBits(1)
            }
            reader.readBits(1) // direct_8x8_inference_flag
            val frameCroppingFlag = reader.readBits(1)

            var cropLeft = 0
            var cropRight = 0
            var cropTop = 0
            var cropBottom = 0

            if (frameCroppingFlag == 1) {
                cropLeft = reader.readUe()
                cropRight = reader.readUe()
                cropTop = reader.readUe()
                cropBottom = reader.readUe()
            }

            val width = ((picWidthInMbsMinus1 + 1) * 16) - (cropLeft + cropRight) * 2
            val height = ((2 - frameMbsOnlyFlag) * (picHeightInMapUnitsMinus1 + 1) * 16) - (cropTop + cropBottom) * 2

            if (width > 0 && height > 0) {
                return Dimensions(width, height)
            }
        } catch (e: Exception) {
            Log.w("H264SpsParser", "Failed to parse SPS dimensions", e)
        }
        return null
    }

    private class BitReader(private val buffer: ByteArray, startOffset: Int) {
        private var byteOffset = startOffset
        private var bitOffset = 0

        fun readBits(n: Int): Int {
            var value = 0
            for (i in 0 until n) {
                if (byteOffset >= buffer.size) return 0
                val bit = (buffer[byteOffset].toInt() ushr (7 - bitOffset)) and 1
                value = (value shl 1) or bit
                bitOffset++
                if (bitOffset == 8) {
                    bitOffset = 0
                    byteOffset++
                }
            }
            return value
        }

        fun readUe(): Int {
            var zeroes = 0
            while (readBits(1) == 0 && zeroes < 32) {
                zeroes++
            }
            return (1 shl zeroes) - 1 + readBits(zeroes)
        }

        fun readSe(): Int {
            val valUe = readUe()
            val sign = if (valUe and 1 == 0) -1 else 1
            return sign * ((valUe + 1) ushr 1)
        }
    }
}
