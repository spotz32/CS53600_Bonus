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
}

