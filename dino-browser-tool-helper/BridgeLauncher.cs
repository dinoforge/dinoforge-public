using System;
using System.Diagnostics;
using System.IO;
using System.Text;

class BridgeLauncher
{
    static int Main(string[] args)
    {
        if (args.Length < 1 || !args[0].StartsWith("chrome-extension://", StringComparison.Ordinal))
            return 1;
        try
        {
            var root = AppDomain.CurrentDomain.BaseDirectory;
            var python = File.ReadAllText(Path.Combine(root, "python-path.txt")).Trim();
            if (!Path.IsPathRooted(python) || !File.Exists(python)) return 2;
            var origin = args[0];
            if (!System.Text.RegularExpressions.Regex.IsMatch(origin, @"\Achrome-extension://[a-p]{32}/\z")) return 3;
            var script = Path.Combine(root, "gpu_bridge.py");
            var start = new ProcessStartInfo(python, "\"" + script + "\" " + origin);
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.RedirectStandardInput = true;
            Console.InputEncoding = new UTF8Encoding(false);
            start.RedirectStandardOutput = true;
            
            using (var child = Process.Start(start))
            {
                var input = Console.OpenStandardInput();
                var length = new byte[4];
                if (!ReadExact(input, length)) return 4;
                var count = BitConverter.ToInt32(length, 0);
                if (count < 1 || count > 4096) return 5;
                var body = new byte[count];
                if (!ReadExact(input, body)) return 6;
                var dst = child.StandardInput.BaseStream;
                dst.Write(length, 0, length.Length);
                dst.Write(body, 0, body.Length);
                dst.Flush();
                dst.Close();
                var output = child.StandardOutput.BaseStream;
                if (!ReadExact(output, length)) return 7;
                count = BitConverter.ToInt32(length, 0);
                if (count < 1 || count > 65536) return 8;
                body = new byte[count];
                if (!ReadExact(output, body)) return 9;
                var console = Console.OpenStandardOutput();
                console.Write(length, 0, length.Length);
                console.Write(body, 0, body.Length);
                console.Flush();
                return 0;
            }
        }
        catch { return 10; }
    }
    static bool ReadExact(Stream file, byte[] buffer)
    {
        int pos = 0;
        while (pos < buffer.Length)
        {
            int n = file.Read(buffer, pos, buffer.Length - pos);
            if (n == 0) return false;
            pos += n;
        }
        return true;
    }
}



