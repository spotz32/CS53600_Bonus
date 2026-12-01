package edu.purdue.cs536.smartglass.protocol;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.FileInputStream;

public final class GestureForestParityTest {
    public static void main(String[] args) throws Exception {
        GestureForest forest = new GestureForest(new FileInputStream(args[0]));
        try (DataInputStream input = new DataInputStream(new BufferedInputStream(new FileInputStream(args[1])))) {
            int samples = input.readInt(), classes = input.readInt();
            double worstFeature = 0, worstScore = 0;
            int differentWinners = 0;
            for (int n = 0; n < samples; n++) {
                float[][] points = new float[21][3];
                for (float[] point : points) { for (int j = 0; j < 3; j++) { point[j] = input.readFloat(); } }
                float[] actual = GestureForest.features(points, input.readUTF());
                float[] expectedFeatures = new float[67];
                for (int j = 0; j < 67; j++) {
                    expectedFeatures[j] = input.readFloat();
                    worstFeature = Math.max(worstFeature, Math.abs(actual[j] - expectedFeatures[j]));
                }
                double[] scores = forest.predict(actual);
                double[] exported = forest.predict(expectedFeatures);
                int expectedWinner = 0, actualWinner = 0;
                double expectedMax = -1;
                for (int c = 0; c < classes; c++) {
                    double expected = input.readDouble();
                    if (Math.abs(exported[c] - expected) > 1e-10) { throw new AssertionError("Forest export mismatch"); }
                    worstScore = Math.max(worstScore, Math.abs(scores[c] - expected));
                    if (expected > expectedMax) { expectedMax = expected; expectedWinner = c; }
                    if (scores[c] > scores[actualWinner]) { actualWinner = c; }
                }
                if (actualWinner != expectedWinner) { differentWinners++; }
            }
            System.out.println("Parity: " + samples + " samples; max feature error=" + worstFeature
                    + "; max score error=" + worstScore + "; different predictions=" + differentWinners);
            if (differentWinners != 0 || worstFeature > 1e-5 || worstScore > 0.005) {
                throw new AssertionError("Android/Python feature or classifier mismatch");
            }
        }
    }
}
