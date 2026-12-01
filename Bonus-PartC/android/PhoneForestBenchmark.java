package edu.purdue.cs536.smartglass.benchmark;

import edu.purdue.cs536.smartglass.protocol.GestureForest;
import java.io.*;
import java.util.*;

/** Runs the production forest evaluator on Android ART; timings exclude I/O. */
public final class PhoneForestBenchmark {
    private static volatile double sink;
    public static void main(String[] args) throws Exception {
        GestureForest model = new GestureForest(new FileInputStream(args[0]));
        int repeats = Integer.parseInt(args[2]);
        float[][] samples;
        try (DataInputStream input = new DataInputStream(new BufferedInputStream(new FileInputStream(args[1])))) {
            int count = input.readInt();
            if (count < 1 || count > 100000) throw new IOException("Invalid sample count");
            samples = new float[count][67];
            for (float[] sample : samples) for (int j=0;j<67;j++) sample[j]=input.readFloat();
        }
        for (int i=0;i<500;i++) sink=model.predict(samples[i%samples.length])[0];
        long[][] nanos = new long[repeats][samples.length];
        double[][][] scores = new double[repeats][samples.length][];
        List<Integer> order = new ArrayList<>();
        for (int i=0;i<samples.length;i++) order.add(i);
        Random random = new Random(Long.parseLong(args[3]));
        for (int repeat=0;repeat<repeats;repeat++) {
            Collections.shuffle(order, random);
            for (int i : order) {
                long start=System.nanoTime();
                double[] result=model.predict(samples[i]);
                long end=System.nanoTime();
                nanos[repeat][i]=end-start;
                scores[repeat][i]=result;
                sink=result[0];
            }
        }
        // Transfer, formatting, model loading and warmup are outside timing windows.
        StringBuilder header=new StringBuilder("repeat,sample,inference_ns");
        for (String label:model.labels) header.append(',').append(label);
        System.out.println(header);
        for (int repeat=0;repeat<repeats;repeat++) for(int i=0;i<samples.length;i++) {
            StringBuilder row=new StringBuilder().append(repeat).append(',').append(i).append(',').append(nanos[repeat][i]);
            for(double score:scores[repeat][i]) row.append(',').append(score);
            System.out.println(row);
        }
    }
}
