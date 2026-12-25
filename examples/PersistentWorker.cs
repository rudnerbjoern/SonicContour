// SPDX-License-Identifier: GPL-3.0-only
// Run with the soniccontour command on PATH. Pass a music folder as the first argument.
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.Json;

public static class PersistentWorker
{
    private static void Exchange(Process worker, object message)
    {
        worker.StandardInput.WriteLine(JsonSerializer.Serialize(message));
        worker.StandardInput.Flush();
        string line = worker.StandardOutput.ReadLine()
            ?? throw new EndOfStreamException("Worker closed its output before replying.");
        using var document = JsonDocument.Parse(line);
        var reply = document.RootElement;
        if (!reply.GetProperty("ok").GetBoolean())
            throw new InvalidOperationException(reply.GetProperty("error").GetString());
        if (reply.TryGetProperty("results", out var results))
            foreach (var item in results.EnumerateArray())
                Console.WriteLine(item.GetRawText());
        else if (reply.TryGetProperty("integrity_summary", out var totals))
            Console.WriteLine(totals.GetRawText());
    }

    public static int Main(string[] args)
    {
        var folder = args.Length > 0 ? args[0] : "Music";
        var start = new ProcessStartInfo("soniccontour", "--serve --summary")
        {
            UseShellExecute = false,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8,
            CreateNoWindow = true
        };
        using var worker = Process.Start(start)
            ?? throw new InvalidOperationException("Could not start SonicContour.");
        try
        {
            Exchange(worker, new { command = "warmup" });
            int index = 0;
            var files = Directory.EnumerateFiles(folder, "*.mp3", SearchOption.AllDirectories);
            foreach (var paths in files.Chunk(16))
                Exchange(worker, new { command = "analyze", id = (index++).ToString(), paths });
            Exchange(worker, new { command = "shutdown" });
        }
        finally
        {
            worker.StandardInput.Close();
            worker.WaitForExit();
        }
        return worker.ExitCode;
    }
}
