package edu.purdue.cs536.smartglass.protocol;

/** Standalone regression test; run with java -cp build/classes/java/main <this file>. */
public final class TapSequenceTest {
    private static void check(boolean condition) {
        if (!condition) { throw new AssertionError("Tap sequence regression"); }
    }

    public static void main(String[] args) {
        TapSequence sequence = new TapSequence();
        check(!sequence.add(1000, 1));
        check(!sequence.add(1200, 1));
        check(sequence.add(1400, 1));
        check(!sequence.add(1600, 1)); // A fourth tap must not toggle again.
        sequence = new TapSequence();
        check(!sequence.add(1000, 2));
        check(sequence.add(1200, 1)); // Firmware BACK then ENTER.
        sequence = new TapSequence();
        check(!sequence.add(1000, 1));
        check(sequence.add(1200, 2)); // Firmware ENTER then BACK.
        sequence = new TapSequence();
        check(!sequence.add(1000, 1));
        check(!sequence.add(1800, 1));
        check(!sequence.add(2600, 1)); // Widely spaced taps do not toggle.
        System.out.println("Tap sequence tests passed.");
    }
}
