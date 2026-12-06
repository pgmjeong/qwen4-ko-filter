using System;
public static class Program
{
    private static int Check(string text, int want)
    {
        int got = TextStats.CountWords(text);
        if (got != want) { Console.WriteLine($"FAIL \"{text}\" got {got} want {want}"); return 1; }
        return 0;
    }
    public static int Main()
    {
        int fails = 0;
        fails += Check("hello world", 2);
        fails += Check("  leading and   trailing  ", 3);
        fails += Check("one", 1);
        fails += Check("", 0);
        fails += Check("   ", 0);
        fails += Check("탭\t으로\n나눈 단어", 4);
        Console.WriteLine(fails != 0 ? $"FAILED {fails}" : "PASS");
        return fails != 0 ? 1 : 0;
    }
}
