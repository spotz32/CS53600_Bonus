package edu.purdue.cs536.smartglass.sender;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.ImageFormat;
import android.graphics.Matrix;
import android.graphics.Rect;
import android.graphics.YuvImage;

import java.io.ByteArrayOutputStream;
import java.io.IOException;

/** Converts the Air 2 camera's NV21 preview buffers into transportable JPEG frames. */
final class JpegEncoder {
    private JpegEncoder() {
    }

    static byte[] encode(
            byte[] nv21,
            int width,
            int height,
            int jpegQuality,
            int rotationDegrees,
            int scaleDivisor
    ) throws IOException {
        if (scaleDivisor < 1) {
            throw new IOException("Scale divisor must be at least 1.");
        }
        if (scaleDivisor == 2 && rotationDegrees == 0 && width % 4 == 0 && height % 4 == 0) {
            // Part A encoded POOR frames twice (JPEG -> Bitmap -> scale -> JPEG; ~17 ms vs
            // ~9 ms at full size). Halving the NV21 buffer directly needs one encode only.
            byte[] half = downscaleNv21ByTwo(nv21, width, height);
            return compressNv21(half, width / 2, height / 2, jpegQuality);
        }
        boolean transformRequired = rotationDegrees != 0 || scaleDivisor != 1;
        ByteArrayOutputStream rawOutput = new ByteArrayOutputStream(width * height / 2);
        YuvImage yuvImage = new YuvImage(nv21, ImageFormat.NV21, width, height, null);
        int firstPassQuality = transformRequired ? 90 : jpegQuality;
        if (!yuvImage.compressToJpeg(
                new Rect(0, 0, width, height), firstPassQuality, rawOutput)) {
            throw new IOException("Android could not encode the NV21 camera frame.");
        }

        byte[] rawJpeg = rawOutput.toByteArray();
        if (!transformRequired) {
            return rawJpeg;
        }

        Bitmap source = BitmapFactory.decodeByteArray(rawJpeg, 0, rawJpeg.length);
        if (source == null) {
            throw new IOException("Android could not decode a frame for transformation.");
        }
        Bitmap scaled = source;
        Bitmap rotated = source;
        try {
            if (scaleDivisor != 1) {
                scaled = Bitmap.createScaledBitmap(
                        source,
                        Math.max(1, width / scaleDivisor),
                        Math.max(1, height / scaleDivisor),
                        true);
            }
            rotated = scaled;
            if (rotationDegrees != 0) {
                Matrix matrix = new Matrix();
                matrix.postRotate(rotationDegrees);
                rotated = Bitmap.createBitmap(
                        scaled, 0, 0, scaled.getWidth(), scaled.getHeight(), matrix, true);
            }
            ByteArrayOutputStream transformedOutput = new ByteArrayOutputStream(rawJpeg.length);
            if (!rotated.compress(
                    Bitmap.CompressFormat.JPEG, jpegQuality, transformedOutput)) {
                throw new IOException("Android could not encode the transformed frame.");
            }
            return transformedOutput.toByteArray();
        } finally {
            if (rotated != source && rotated != scaled && !rotated.isRecycled()) {
                rotated.recycle();
            }
            if (scaled != source && !scaled.isRecycled()) {
                scaled.recycle();
            }
            if (!source.isRecycled()) {
                source.recycle();
            }
        }
    }

    private static byte[] compressNv21(byte[] nv21, int width, int height, int quality)
            throws IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream(width * height / 4);
        YuvImage image = new YuvImage(nv21, ImageFormat.NV21, width, height, null);
        if (!image.compressToJpeg(new Rect(0, 0, width, height), quality, output)) {
            throw new IOException("Android could not encode the NV21 camera frame.");
        }
        return output.toByteArray();
    }

    /**
     * Halves an NV21 frame: luma is a 2x2 box average, chroma takes every other VU pair of
     * every other chroma row. Requires width and height divisible by 4.
     */
    static byte[] downscaleNv21ByTwo(byte[] nv21, int width, int height) {
        int outWidth = width / 2;
        int outHeight = height / 2;
        byte[] out = new byte[outWidth * outHeight * 3 / 2];
        for (int y = 0; y < outHeight; y++) {
            int row0 = 2 * y * width;
            int row1 = row0 + width;
            int outRow = y * outWidth;
            for (int x = 0; x < outWidth; x++) {
                int ix = 2 * x;
                int sum = (nv21[row0 + ix] & 0xff) + (nv21[row0 + ix + 1] & 0xff)
                        + (nv21[row1 + ix] & 0xff) + (nv21[row1 + ix + 1] & 0xff);
                out[outRow + x] = (byte) ((sum + 2) >> 2);
            }
        }
        int inChroma = width * height;
        int outChroma = outWidth * outHeight;
        for (int j = 0; j < outHeight / 2; j++) {
            int inRow = inChroma + 2 * j * width;
            int outRow = outChroma + j * outWidth;
            for (int i = 0; i < outWidth / 2; i++) {
                out[outRow + 2 * i] = nv21[inRow + 4 * i];         // V
                out[outRow + 2 * i + 1] = nv21[inRow + 4 * i + 1]; // U
            }
        }
        return out;
    }
}

