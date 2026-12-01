package edu.purdue.cs536.smartglass.protocol;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.Locale;

/** Portable evaluator of the exported scikit-learn forest, including its feature transform. */
public final class GestureForest {
    public static final String FEATURE_VERSION = "canonical-xyz-direction-v2";
    public final String[] labels;
    public final boolean demoOnly;
    private final Tree[] trees;

    private static final class Tree {
        int[] left, right, feature;
        double[] threshold;
        double[][] probabilities;
    }

    public GestureForest(InputStream stream) throws IOException {
        try (DataInputStream input = new DataInputStream(new BufferedInputStream(stream))) {
            if (input.readInt() != 0x43535246 || input.readInt() != 1
                    || !FEATURE_VERSION.equals(input.readUTF())) {
                throw new IOException("Unsupported gesture model. Export the current trained classifier.");
            }
            demoOnly = input.readBoolean();
            if (input.readInt() != 67) { throw new IOException("Incorrect feature count"); }
            int classes = input.readInt();
            if (classes < 12 || classes > 1000) { throw new IOException("Invalid gesture class count"); }
            labels = new String[classes];
            for (int i = 0; i < classes; i++) { labels[i] = input.readUTF(); }
            int count = input.readInt();
            if (count < 1 || count > 10000) { throw new IOException("Invalid forest size"); }
            trees = new Tree[count];
            for (int t = 0; t < count; t++) {
                int nodes = input.readInt();
                if (nodes < 1 || nodes > 1000000) { throw new IOException("Invalid tree size"); }
                Tree tree = new Tree();
                tree.left = new int[nodes]; tree.right = new int[nodes]; tree.feature = new int[nodes];
                tree.threshold = new double[nodes]; tree.probabilities = new double[nodes][];
                for (int n = 0; n < nodes; n++) {
                    tree.left[n] = input.readInt(); tree.right[n] = input.readInt();
                    tree.feature[n] = input.readInt(); tree.threshold[n] = input.readDouble();
                    if (tree.left[n] == -1) {
                        tree.probabilities[n] = new double[classes];
                        for (int c = 0; c < classes; c++) { tree.probabilities[n][c] = input.readDouble(); }
                    } else if (tree.left[n] <= n || tree.left[n] >= nodes || tree.right[n] <= n
                            || tree.right[n] >= nodes || tree.feature[n] < 0 || tree.feature[n] >= 67) {
                        throw new IOException("Invalid tree branch");
                    }
                }
                trees[t] = tree;
            }
        }
    }

    public double[] predict(float[] features) {
        if (features.length != 67) { throw new IllegalArgumentException("Expected 67 features"); }
        double[] result = new double[labels.length];
        for (Tree tree : trees) {
            int node = 0;
            while (tree.left[node] != -1) {
                node = features[tree.feature[node]] <= tree.threshold[node] ? tree.left[node] : tree.right[node];
            }
            for (int c = 0; c < labels.length; c++) { result[c] += tree.probabilities[node][c]; }
        }
        for (int c = 0; c < labels.length; c++) { result[c] /= trees.length; }
        return result;
    }

    public static float[] features(float[][] input, String handedness) {
        if (input.length != 21) { throw new IllegalArgumentException("Expected 21 landmarks"); }
        float[][] points = new float[21][3];
        for (int i = 0; i < 21; i++) {
            if (input[i].length != 3) { throw new IllegalArgumentException("Expected xyz coordinates"); }
            for (int j = 0; j < 3; j++) {
                if (!Float.isFinite(input[i][j])) { throw new IllegalArgumentException("Nonfinite landmark"); }
                points[i][j] = input[i][j] - input[0][j];
            }
        }
        float scale = (float) Math.sqrt(points[9][0] * points[9][0] + points[9][1] * points[9][1]);
        if (scale < 1e-6f) { throw new IllegalArgumentException("Degenerate palm axis"); }
        for (float[] point : points) { for (int j = 0; j < 3; j++) { point[j] /= scale; } }
        float[] result = new float[67];
        result[63] = points[9][0]; result[64] = points[9][1];
        result[65] = points[4][0]; result[66] = points[4][1];
        double rotation = -Math.PI / 2 - Math.atan2(points[9][1], points[9][0]);
        float cosine = (float) Math.cos(rotation), sine = (float) Math.sin(rotation);
        boolean left = handedness.toLowerCase(Locale.ROOT).startsWith("left");
        for (int i = 0; i < 21; i++) {
            result[3 * i] = (cosine * points[i][0] - sine * points[i][1]) * (left ? -1 : 1);
            result[3 * i + 1] = sine * points[i][0] + cosine * points[i][1];
            result[3 * i + 2] = points[i][2];
        }
        if (left) { result[63] *= -1; result[65] *= -1; }
        return result;
    }
}
