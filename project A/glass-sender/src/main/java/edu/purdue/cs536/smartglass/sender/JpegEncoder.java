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
            int rotationDegrees
    ) throws IOException {
        ByteArrayOutputStream rawOutput = new ByteArrayOutputStream(width * height / 2);
        YuvImage yuvImage = new YuvImage(nv21, ImageFormat.NV21, width, height, null);
        if (!yuvImage.compressToJpeg(new Rect(0, 0, width, height), jpegQuality, rawOutput)) {
            throw new IOException("Android could not encode the NV21 camera frame.");
        }

        byte[] rawJpeg = rawOutput.toByteArray();
        if (rotationDegrees == 0) {
            return rawJpeg;
        }

        Bitmap source = BitmapFactory.decodeByteArray(rawJpeg, 0, rawJpeg.length);
        if (source == null) {
            throw new IOException("Android could not decode a frame for rotation.");
        }
        Matrix matrix = new Matrix();
        matrix.postRotate(rotationDegrees);
        Bitmap rotated = Bitmap.createBitmap(
                source, 0, 0, source.getWidth(), source.getHeight(), matrix, true);
        ByteArrayOutputStream rotatedOutput = new ByteArrayOutputStream(rawJpeg.length);
        if (!rotated.compress(Bitmap.CompressFormat.JPEG, jpegQuality, rotatedOutput)) {
            source.recycle();
            if (rotated != source) {
                rotated.recycle();
            }
            throw new IOException("Android could not encode the rotated frame.");
        }
        source.recycle();
        if (rotated != source) {
            rotated.recycle();
        }
        return rotatedOutput.toByteArray();
    }
}

