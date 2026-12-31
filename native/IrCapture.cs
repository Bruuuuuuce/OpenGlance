using System;
using System.IO;
using System.Linq;
using System.Threading;
using Windows.Foundation;
using Windows.Graphics.Imaging;
using Windows.Media.Capture;
using Windows.Media.Capture.Frames;
using Windows.Storage.Streams;

namespace OpenGlance.Native
{
    internal static class Program
    {
        private static volatile bool _stop = false;
        private static volatile bool _fastQuit = false;
        private static volatile int _targetTorch = 100;
        private static readonly ManualResetEventSlim _stopEv = new ManualResetEventSlim(false);

        private static T AwaitOp<T>(IAsyncOperation<T> op)
        {
            if (op.Status == AsyncStatus.Completed) return op.GetResults();
            using (var ev = new ManualResetEventSlim(false))
            {
                op.Completed = (info, status) => ev.Set();
                ev.Wait();
            }
            if (op.Status == AsyncStatus.Error) throw op.ErrorCode ?? new Exception("WinRT IAsyncOperation failed");
            return op.GetResults();
        }

        private static void AwaitAct(IAsyncAction act)
        {
            if (act.Status == AsyncStatus.Completed) { act.GetResults(); return; }
            using (var ev = new ManualResetEventSlim(false))
            {
                act.Completed = (info, status) => ev.Set();
                ev.Wait();
            }
            if (act.Status == AsyncStatus.Error) throw act.ErrorCode ?? new Exception("WinRT IAsyncAction failed");
            act.GetResults();
        }

        private static byte[] ReadBufferBytes(IBuffer buf, int count)
        {
            byte[] data = new byte[count];
            using (var dr = DataReader.FromBuffer(buf))
            {
                dr.ReadBytes(data);
            }
            return data;
        }

        private static int Main(string[] args)
        {
            double targetFps = 12.0;
            bool deFlicker = true;
            int initTorch = 100;
            string reqKind = "auto";
            string reqDevice = "";
            bool listOnly = false;
            int targetWidth = 640;
            int warmupMs = 0;
            int maxFrames = 0;
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--list")
                {
                    listOnly = true;
                }
                else if (args[i] == "--fps" && i + 1 < args.Length)
                {
                    double v;
                    if (double.TryParse(args[i + 1], out v) && v >= 0.5 && v <= 30.0) targetFps = v;
                }
                else if (args[i] == "--torch" && i + 1 < args.Length)
                {
                    int tv;
                    if (int.TryParse(args[i + 1], out tv))
                    {
                        initTorch = Math.Max(0, Math.Min(100, tv));
                    }
                }
                else if (args[i] == "--kind" && i + 1 < args.Length)
                {
                    reqKind = (args[i + 1] ?? "auto").Trim().ToLowerInvariant();
                }
                else if (args[i] == "--device" && i + 1 < args.Length)
                {
                    reqDevice = (args[i + 1] ?? "").Trim();
                }
                else if (args[i] == "--target-width" && i + 1 < args.Length)
                {
                    int tw;
                    if (int.TryParse(args[i + 1], out tw))
                    {
                        targetWidth = Math.Max(320, Math.Min(3840, tw));
                    }
                }
                else if (args[i] == "--warmup-ms" && i + 1 < args.Length)
                {
                    int wm;
                    if (int.TryParse(args[i + 1], out wm))
                    {
                        warmupMs = Math.Max(0, Math.Min(5000, wm));
                    }
                }
                else if (args[i] == "--max-frames" && i + 1 < args.Length)
                {
                    int mf;
                    if (int.TryParse(args[i + 1], out mf))
                    {
                        maxFrames = Math.Max(0, Math.Min(20, mf));
                    }
                }
                else if (args[i] == "--no-deflicker")
                {
                    deFlicker = false;
                }
            }

            if (listOnly)
            {
                try
                {
                    return ListDevices();
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine("FATAL: " + ex.Message);
                    return 1;
                }
            }

            _targetTorch = initTorch;

            // In continuous streaming mode, watch stdin for live commands ("TORCH <0..100>", "FASTQUIT") and parent EOF.
            // In finite snapshot mode (--max-frames > 0), skip stdin EOF watch so DEVNULL callers do not abort capture.
            if (maxFrames == 0)
            {
                Thread stdinWatcher = new Thread(() =>
                {
                    try
                    {
                        using (var sr = new StreamReader(Console.OpenStandardInput()))
                        {
                            while (!_stop)
                            {
                                string line = sr.ReadLine();
                                if (line == null) { _stop = true; _stopEv.Set(); break; }
                                string trimmed = line.Trim();
                                if (trimmed.StartsWith("TORCH ", StringComparison.OrdinalIgnoreCase))
                                {
                                    int tv;
                                    if (int.TryParse(trimmed.Substring(6).Trim(), out tv))
                                    {
                                        _targetTorch = Math.Max(0, Math.Min(100, tv));
                                    }
                                }
                                else if (string.Equals(trimmed, "FASTQUIT", StringComparison.OrdinalIgnoreCase)
                                      || string.Equals(trimmed, "QUIT", StringComparison.OrdinalIgnoreCase))
                                {
                                    _fastQuit = true;
                                    _stop = true;
                                    _stopEv.Set();
                                    break;
                                }
                            }
                        }
                    }
                    catch { _stop = true; _stopEv.Set(); }
                });
                stdinWatcher.IsBackground = true;
                stdinWatcher.Start();
            }

            Console.CancelKeyPress += (s, e) => { e.Cancel = true; _stop = true; _stopEv.Set(); };

            try
            {
                return Run(targetFps, deFlicker, reqKind, reqDevice, targetWidth, warmupMs, maxFrames);
            }
            catch (Exception ex)
            {
                Exception root = ex;
                while (root.InnerException != null) root = root.InnerException;
                Console.Error.WriteLine("FATAL: " + root.GetType().Name + ": " + root.Message);
                return 1;
            }
        }

        private static int ListDevices()
        {
            var groups = AwaitOp(MediaFrameSourceGroup.FindAllAsync());
            foreach (var g in groups)
            {
                bool hasIr = g.SourceInfos.Any(si => si.SourceKind == MediaFrameSourceKind.Infrared);
                bool hasColor = g.SourceInfos.Any(si => si.SourceKind == MediaFrameSourceKind.Color);
                string cleanName = (g.DisplayName ?? "Camera").Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' ').Trim();
                string cleanId = (g.Id ?? "").Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' ').Trim();
                if (hasIr)
                {
                    Console.WriteLine("DEVICE\tir\t" + cleanName + "\t" + cleanId);
                }
                if (hasColor)
                {
                    Console.WriteLine("DEVICE\tcolor\t" + cleanName + "\t" + cleanId);
                }
            }
            return 0;
        }

        private static bool MatchesDevice(MediaFrameSourceGroup g, string reqDevice)
        {
            if (string.IsNullOrEmpty(reqDevice)) return true;
            if (string.Equals(g.Id, reqDevice, StringComparison.OrdinalIgnoreCase)) return true;
            if (string.Equals(g.DisplayName, reqDevice, StringComparison.OrdinalIgnoreCase)) return true;
            return (g.DisplayName ?? "").IndexOf(reqDevice, StringComparison.OrdinalIgnoreCase) >= 0;
        }

        private static int Run(double targetFps, bool deFlicker, string reqKind, string reqDevice, int targetWidth, int warmupMs, int maxFrames)
        {
            var groups = AwaitOp(MediaFrameSourceGroup.FindAllAsync());
            MediaFrameSourceGroup grp = null;
            MediaFrameSourceKind chosenKind = MediaFrameSourceKind.Infrared;

            bool allowIr = (reqKind == "auto" || reqKind == "ir");
            bool allowColor = (reqKind == "auto" || reqKind == "color");

            // 1. Prefer Infrared when allowed
            if (allowIr)
            {
                if (!string.IsNullOrEmpty(reqDevice))
                {
                    foreach (var g in groups)
                    {
                        if (g.SourceInfos.Any(si => si.SourceKind == MediaFrameSourceKind.Infrared) && MatchesDevice(g, reqDevice))
                        {
                            grp = g;
                            chosenKind = MediaFrameSourceKind.Infrared;
                            break;
                        }
                    }
                }
                if (grp == null && string.IsNullOrEmpty(reqDevice))
                {
                    foreach (var g in groups)
                    {
                        if (string.Equals(g.DisplayName, "Integrated IR Camera", StringComparison.OrdinalIgnoreCase)
                            && g.SourceInfos.Any(si => si.SourceKind == MediaFrameSourceKind.Infrared))
                        {
                            grp = g;
                            chosenKind = MediaFrameSourceKind.Infrared;
                            break;
                        }
                    }
                }
                if (grp == null && string.IsNullOrEmpty(reqDevice))
                {
                    foreach (var g in groups)
                    {
                        if (g.SourceInfos.Any(si => si.SourceKind == MediaFrameSourceKind.Infrared))
                        {
                            grp = g;
                            chosenKind = MediaFrameSourceKind.Infrared;
                            break;
                        }
                    }
                }
            }

            // 2. Fall back to (or explicitly select) Color RGB camera
            if (grp == null && allowColor)
            {
                foreach (var g in groups)
                {
                    if (g.SourceInfos.Any(si => si.SourceKind == MediaFrameSourceKind.Color) && MatchesDevice(g, reqDevice))
                    {
                        grp = g;
                        chosenKind = MediaFrameSourceKind.Color;
                        break;
                    }
                }
            }

            if (grp == null)
            {
                Console.Error.WriteLine(reqKind == "ir"
                    ? "ERROR: Infrared camera not found."
                    : "ERROR: No compatible camera found.");
                return 2;
            }
            bool isColorMode = (chosenKind == MediaFrameSourceKind.Color);

            var settings = new MediaCaptureInitializationSettings
            {
                SourceGroup = grp,
                StreamingCaptureMode = StreamingCaptureMode.Video,
                MemoryPreference = MediaCaptureMemoryPreference.Cpu,
                SharingMode = MediaCaptureSharingMode.ExclusiveControl
            };

            MediaCapture mc = new MediaCapture();
            bool isShared = false;
            try
            {
                AwaitAct(mc.InitializeAsync(settings));
            }
            catch
            {
                try { mc.Dispose(); } catch { }
                Thread.Sleep(700);
                mc = new MediaCapture();
                try
                {
                    AwaitAct(mc.InitializeAsync(settings));
                }
                catch
                {
                    try { mc.Dispose(); } catch { }
                    settings.SharingMode = MediaCaptureSharingMode.SharedReadOnly;
                    isShared = true;
                    mc = new MediaCapture();
                    AwaitAct(mc.InitializeAsync(settings));
                }
            }

            MediaFrameReader reader = null;
            try
            {
                try
                {
                    mc.Failed += (sender, err) =>
                    {
                        _fastQuit = true;
                        _stop = true;
                        _stopEv.Set();
                    };
                }
                catch { }
                try
                {
                    mc.CameraStreamStateChanged += (sender, argsObj) =>
                    {
                        try
                        {
                            if (mc.CameraStreamState == Windows.Media.Devices.CameraStreamState.Shutdown)
                            {
                                _fastQuit = true;
                                _stop = true;
                                _stopEv.Set();
                            }
                        }
                        catch { }
                    };
                }
                catch { }

                MediaFrameSource src = null;
                foreach (var kv in mc.FrameSources)
                {
                    if (kv.Value.Info.SourceKind == chosenKind)
                    {
                        src = kv.Value;
                        break;
                    }
                }
                if (src == null)
                {
                    Console.Error.WriteLine("ERROR: Selected camera frame source missing.");
                    return 3;
                }

                if (!isShared)
                {
                    MediaFrameFormat bestFmt = null;
                    if (isColorMode)
                    {
                        if (targetWidth >= 1000)
                        {
                            // High-res still capture mode: pick highest crisp format up to targetWidth (e.g. 1920x1080 or 1280x720)
                            long bestPx = 0;
                            double bestFps = 0;
                            foreach (var f in src.SupportedFormats)
                            {
                                int fw = (int)f.VideoFormat.Width;
                                int fh = (int)f.VideoFormat.Height;
                                if (fw < 320 || fh < 240 || fw > targetWidth) continue;
                                double fps = f.FrameRate.Denominator > 0
                                    ? (double)f.FrameRate.Numerator / f.FrameRate.Denominator
                                    : 0.0;
                                if (fps > 0 && fps < 10.0) continue;
                                long px = (long)fw * (long)fh;
                                if (px > bestPx || (px == bestPx && fps > bestFps))
                                {
                                    bestPx = px;
                                    bestFps = fps;
                                    bestFmt = f;
                                }
                            }
                        }
                        if (bestFmt == null)
                        {
                            // Low-CPU monitoring mode: pick format nearest targetWidth (default 640x480) @ >=10 fps
                            int targetH = (int)Math.Round(targetWidth * 0.75);
                            double bestScore = double.MaxValue;
                            foreach (var f in src.SupportedFormats)
                            {
                                int fw = (int)f.VideoFormat.Width;
                                int fh = (int)f.VideoFormat.Height;
                                if (fw < 320 || fh < 240) continue;
                                double fps = f.FrameRate.Denominator > 0
                                    ? (double)f.FrameRate.Numerator / f.FrameRate.Denominator
                                    : 0.0;
                                if (fps > 0 && fps < 10.0) continue;
                                double score = Math.Abs(fw - targetWidth) * 1.5 + Math.Abs(fh - targetH) + (fw > Math.Max(1280, targetWidth) ? 800.0 : 0.0);
                                if (score < bestScore)
                                {
                                    bestScore = score;
                                    bestFmt = f;
                                }
                            }
                        }
                    }
                    else
                    {
                        long bestPx = 0;
                        double bestFps = 0;
                        foreach (var f in src.SupportedFormats)
                        {
                            long px = (long)f.VideoFormat.Width * (long)f.VideoFormat.Height;
                            double fps = f.FrameRate.Denominator > 0
                                ? (double)f.FrameRate.Numerator / f.FrameRate.Denominator
                                : 0.0;
                            if (px > bestPx || (px == bestPx && fps > bestFps))
                            {
                                bestPx = px;
                                bestFps = fps;
                                bestFmt = f;
                            }
                        }
                    }
                    if (bestFmt != null)
                    {
                        try { AwaitAct(src.SetFormatAsync(bestFmt)); } catch { }
                    }
                }

                var cf = src.CurrentFormat;
                reader = AwaitOp(mc.CreateFrameReaderAsync(src));
                var status = AwaitOp(reader.StartAsync());
                if (status != MediaFrameReaderStartStatus.Success)
                {
                    Console.Error.WriteLine("ERROR: MediaFrameReader start failed: " + status);
                    return 4;
                }

                // Enable IR illuminator (TorchControl) + smooth highlight-aware manual exposure ONLY for Infrared mode
                Windows.Media.Devices.TorchControl torchCtrl = null;
                Windows.Media.Devices.ExposureControl expCtrl = null;
                long expMinT = 0, expMaxT = 0, expStepT = 1;
                long aeMinT = 0, aeMaxT = 0, curExpT = -1;
                bool isRealtekScale = false;
                bool torchSupported = false;
                int appliedTorch = -1;
                DateTime lastAeAdjust = DateTime.MinValue;
                if (!isShared && !isColorMode)
                {
                    try
                    {
                        var exp = mc.VideoDeviceController.ExposureControl;
                        if (exp != null && exp.Supported)
                        {
                            expMinT = exp.Min.Ticks;
                            expMaxT = exp.Max.Ticks;
                            expStepT = Math.Max(1L, exp.Step.Ticks);
                            isRealtekScale = (expMaxT > expMinT && expMaxT <= 5000L);
                            if (expMaxT > expMinT)
                            {
                                try { AwaitAct(exp.SetAutoAsync(false)); } catch { }
                                long initT;
                                if (isRealtekScale)
                                {
                                    // Realtek DMFT IR pulse scale (0..3680): linear 35..560, saturates past ~600
                                    aeMinT = Math.Max(expMinT, Math.Max(expStepT, 35L));
                                    aeMaxT = Math.Min(expMaxT, 560L);
                                    initT = Math.Max(aeMinT, Math.Min(aeMaxT, 240L));
                                }
                                else
                                {
                                    aeMinT = expMinT + (expMaxT - expMinT) / 100L;
                                    aeMaxT = expMinT + ((expMaxT - expMinT) * 65L) / 100L;
                                    initT = expMinT + ((expMaxT - expMinT) * 15L) / 100L;
                                }
                                initT = expMinT + ((initT - expMinT) / expStepT) * expStepT;
                                try
                                {
                                    AwaitAct(exp.SetValueAsync(TimeSpan.FromTicks(initT)));
                                    expCtrl = exp;
                                    curExpT = initT;
                                    lastAeAdjust = DateTime.UtcNow;
                                }
                                catch { }
                            }
                        }
                    }
                    catch { }
                    try
                    {
                        var tc = mc.VideoDeviceController.TorchControl;
                        if (tc != null && tc.Supported)
                        {
                            torchCtrl = tc;
                            torchSupported = true;
                            appliedTorch = _targetTorch;
                            ApplyTorch(torchCtrl, appliedTorch, isRealtekScale);
                        }
                    }
                    catch { }
                }

                Console.Error.WriteLine(string.Format(
                    "READY: camera='{0}' kind={1} mode={2} format={3}x{4} subtype={5} torch={6}",
                    grp.DisplayName,
                    isColorMode ? "color" : "ir",
                    isShared ? "SharedReadOnly" : "ExclusiveControl",
                    cf != null ? cf.VideoFormat.Width : 0,
                    cf != null ? cf.VideoFormat.Height : 0,
                    cf != null ? cf.Subtype : "?",
                    torchSupported ? 1 : 0
                ));

                Stream stdout = Console.OpenStandardOutput();
                byte[] header = new byte[20];
                header[0] = (byte)'I';
                header[1] = (byte)'R';
                header[2] = (byte)'F';
                header[3] = (byte)'1';

                int intervalMs = Math.Max(20, (int)Math.Round(1000.0 / targetFps));
                double peak = 0.0;
                double smoothLo = -1.0, smoothSpan = -1.0;
                // 1024-entry Log-HDR tone LUT: lifts dim background cleanly while keeping skin highlights natural
                const double logA = 2.0;
                double logDen = Math.Log(1.0 + logA);
                byte[] toneLut = new byte[1024];
                for (int gi = 0; gi < 1024; gi++)
                {
                    double x = gi / 1023.0;
                    double y = Math.Log(1.0 + logA * x) / logDen;
                    toneLut[gi] = (byte)Math.Min(255, Math.Max(0, (int)Math.Round(255.0 * y)));
                }
                int[] hist10 = new int[1024];
                int[] hist8 = new int[256];
                byte[] grayOut = null;
                byte[] bgrOut = null;
                Windows.Storage.Streams.Buffer rawBuf = null;
                int rawBufCap = 0;
                DateTime lastEmit = DateTime.MinValue;
                DateTime streamStart = DateTime.UtcNow;
                int emittedCount = 0;
                int snapshotTimeoutMs = maxFrames > 0 ? (warmupMs + maxFrames * Math.Max(1500, intervalMs * 3) + 6000) : 0;

                while (!_stop)
                {
                    DateTime now = DateTime.UtcNow;
                    if (snapshotTimeoutMs > 0 && (now - streamStart).TotalMilliseconds > snapshotTimeoutMs)
                    {
                        break;
                    }

                    if (torchCtrl != null)
                    {
                        int desiredTorch = _targetTorch;
                        if (desiredTorch != appliedTorch)
                        {
                            appliedTorch = desiredTorch;
                            ApplyTorch(torchCtrl, appliedTorch, isRealtekScale);
                            peak = 0.0; // avoid de-flicker false drops after torch change
                            lastAeAdjust = DateTime.UtcNow.AddMilliseconds(-300.0);
                        }
                    }

                    if (warmupMs > 0 && (now - streamStart).TotalMilliseconds < warmupMs)
                    {
                        using (var warmFrame = reader.TryAcquireLatestFrame()) { }
                        _stopEv.Wait(25);
                        continue;
                    }

                    int waitMs = intervalMs - (int)(now - lastEmit).TotalMilliseconds;
                    if (waitMs > 5)
                    {
                        _stopEv.Wait(Math.Min(waitMs, 40));
                        continue;
                    }

                    using (var frame = reader.TryAcquireLatestFrame())
                    {
                        if (frame == null || frame.VideoMediaFrame == null || frame.VideoMediaFrame.SoftwareBitmap == null)
                        {
                            _stopEv.Wait(15);
                            continue;
                        }

                        var sb = frame.VideoMediaFrame.SoftwareBitmap;
                        int w = sb.PixelWidth;
                        int h = sb.PixelHeight;
                        int pixels = w * h;
                        var pf = sb.BitmapPixelFormat;

                        if (grayOut == null || grayOut.Length != pixels)
                        {
                            grayOut = new byte[pixels];
                        }

                        uint bitCode = 1;
                        int mean10 = 0;
                        int aeP995 = -1;
                        int aeP999 = -1;

                        if (isColorMode)
                        {
                            using (var bgra = SoftwareBitmap.Convert(sb, BitmapPixelFormat.Bgra8, BitmapAlphaMode.Premultiplied))
                            {
                                int need = pixels * 4;
                                if (rawBuf == null || rawBufCap < need)
                                {
                                    rawBuf = new Windows.Storage.Streams.Buffer((uint)need);
                                    rawBufCap = need;
                                }
                                bgra.CopyToBuffer(rawBuf);
                                byte[] raw = ReadBufferBytes(rawBuf, need);
                                int bgrNeed = pixels * 3;
                                if (bgrOut == null || bgrOut.Length != bgrNeed)
                                {
                                    bgrOut = new byte[bgrNeed];
                                }
                                long lumaSum = 0;
                                for (int i = 0, si = 0, di = 0; i < pixels; i++, si += 4, di += 3)
                                {
                                    byte b = raw[si];
                                    byte g = raw[si + 1];
                                    byte r = raw[si + 2];
                                    bgrOut[di] = b;
                                    bgrOut[di + 1] = g;
                                    bgrOut[di + 2] = r;
                                    lumaSum += (29 * b + 150 * g + 77 * r) >> 8;
                                }
                                mean10 = (int)((lumaSum / Math.Max(1, pixels)) * 4);
                                bitCode = 1;
                            }

                            uint cFlags = (isShared ? 1u : 0u) | (bitCode << 1) | 16u;
                            WriteUInt32LE(header, 4, (uint)w);
                            WriteUInt32LE(header, 8, (uint)h);
                            WriteUInt32LE(header, 12, cFlags);
                            WriteUInt32LE(header, 16, (uint)Math.Max(0, mean10));
                            try
                            {
                                stdout.Write(header, 0, 20);
                                stdout.Write(bgrOut, 0, pixels * 3);
                                stdout.Flush();
                            }
                            catch
                            {
                                _stop = true;
                                break;
                            }
                            lastEmit = DateTime.UtcNow;
                            emittedCount++;
                            if (maxFrames > 0 && emittedCount >= maxFrames)
                            {
                                _stop = true;
                                break;
                            }
                            continue;
                        }

                        if (pf == BitmapPixelFormat.Yuy2 || pf == BitmapPixelFormat.Gray16)
                        {
                            int need = pixels * 2;
                            if (rawBuf == null || rawBufCap < need)
                            {
                                rawBuf = new Windows.Storage.Streams.Buffer((uint)need);
                                rawBufCap = need;
                            }
                            sb.CopyToBuffer(rawBuf);
                            byte[] raw = ReadBufferBytes(rawBuf, need);

                            int maxOdd = 0;
                            int step = Math.Max(1, pixels / 4096);
                            for (int i = 0; i < pixels; i += step)
                            {
                                int hi = raw[i * 2 + 1];
                                if (hi > maxOdd) maxOdd = hi;
                            }

                            if (pf == BitmapPixelFormat.Gray16 || maxOdd <= 15)
                            {
                                int shiftTo10 = (pf == BitmapPixelFormat.Gray16) ? 6 : ((maxOdd <= 3) ? 0 : 2);
                                bitCode = (pf == BitmapPixelFormat.Gray16) ? 4u : ((maxOdd <= 3) ? 2u : 3u);
                                Array.Clear(hist10, 0, 1024);
                                long sum = 0;
                                for (int i = 0; i < pixels; i++)
                                {
                                    int v = (raw[i * 2] | (raw[i * 2 + 1] << 8)) >> shiftTo10;
                                    if (v < 0) v = 0;
                                    if (v > 1023) v = 1023;
                                    hist10[v]++;
                                    sum += v;
                                }
                                mean10 = (int)(sum / Math.Max(1, pixels));

                                // Single-pass percentiles for highlight-aware AE + headroom Log-HDR tone mapping
                                int loCut = pixels / 50;                        // 2.0%
                                int p995Cut = pixels - Math.Max(1, pixels / 200); // 99.5%
                                int p998Cut = pixels - Math.Max(1, pixels / 500); // 99.8%
                                int p999Cut = pixels - Math.Max(1, pixels / 1000); // 99.9%
                                int acc = 0, pLo = 0, p995 = 1023, p998 = 1023, p999 = 1023;
                                bool gotLo = false, got995 = false, got998 = false;
                                for (int b = 0; b < 1024; b++)
                                {
                                    acc += hist10[b];
                                    if (!gotLo && acc >= loCut) { pLo = b; gotLo = true; }
                                    if (!got995 && acc >= p995Cut) { p995 = b; got995 = true; }
                                    if (!got998 && acc >= p998Cut) { p998 = b; got998 = true; }
                                    if (acc >= p999Cut) { p999 = b; break; }
                                }
                                aeP995 = p995;
                                aeP999 = p999;

                                // Headroom-preserving span: keeps face highlights crisp (~165-210/255) without forehead blowout
                                double targetSpan = Math.Max(280.0, Math.Max((p995 - pLo) / 0.72, Math.Max((p998 - pLo) * 1.12, (p999 - pLo) * 1.08)));
                                if (smoothLo < 0 || Math.Abs(targetSpan - smoothSpan) > 140.0 || Math.Abs(pLo - smoothLo) > 80.0)
                                {
                                    smoothLo = pLo;
                                    smoothSpan = targetSpan;
                                }
                                else
                                {
                                    smoothLo = smoothLo * 0.80 + pLo * 0.20;
                                    smoothSpan = smoothSpan * 0.80 + targetSpan * 0.20;
                                }
                                double span = Math.Max(280.0, smoothSpan);
                                double scale = 1023.0 / span;
                                for (int i = 0; i < pixels; i++)
                                {
                                    int v = (raw[i * 2] | (raw[i * 2 + 1] << 8)) >> shiftTo10;
                                    int idx = (int)((v - smoothLo) * scale);
                                    if (idx < 0) idx = 0;
                                    if (idx > 1023) idx = 1023;
                                    grayOut[i] = toneLut[idx];
                                }
                            }
                            else
                            {
                                bitCode = 1;
                                Array.Clear(hist8, 0, 256);
                                long sum = 0;
                                for (int i = 0; i < pixels; i++)
                                {
                                    int v = raw[i * 2];
                                    hist8[v]++;
                                    sum += v;
                                }
                                mean10 = (int)((sum / Math.Max(1, pixels)) * 4);
                                int p995_8, p999_8;
                                StretchHist8(raw, 2, pixels, hist8, grayOut, out p995_8, out p999_8);
                                aeP995 = p995_8 * 4;
                                aeP999 = p999_8 * 4;
                            }
                        }
                        else if (pf == BitmapPixelFormat.Gray8)
                        {
                            if (rawBuf == null || rawBufCap < pixels)
                            {
                                rawBuf = new Windows.Storage.Streams.Buffer((uint)pixels);
                                rawBufCap = pixels;
                            }
                            sb.CopyToBuffer(rawBuf);
                            byte[] raw = ReadBufferBytes(rawBuf, pixels);
                            Array.Clear(hist8, 0, 256);
                            long sum = 0;
                            for (int i = 0; i < pixels; i++) { hist8[raw[i]]++; sum += raw[i]; }
                            mean10 = (int)((sum / Math.Max(1, pixels)) * 4);
                            int p995_8, p999_8;
                            StretchHist8(raw, 1, pixels, hist8, grayOut, out p995_8, out p999_8);
                            aeP995 = p995_8 * 4;
                            aeP999 = p999_8 * 4;
                        }
                        else
                        {
                            using (var bgra = SoftwareBitmap.Convert(sb, BitmapPixelFormat.Bgra8, BitmapAlphaMode.Premultiplied))
                            {
                                int need = pixels * 4;
                                if (rawBuf == null || rawBufCap < need)
                                {
                                    rawBuf = new Windows.Storage.Streams.Buffer((uint)need);
                                    rawBufCap = need;
                                }
                                bgra.CopyToBuffer(rawBuf);
                                byte[] raw = ReadBufferBytes(rawBuf, need);
                                Array.Clear(hist8, 0, 256);
                                long sum = 0;
                                for (int i = 0; i < pixels; i++) { int v = raw[i * 4]; hist8[v]++; sum += v; }
                                mean10 = (int)((sum / Math.Max(1, pixels)) * 4);
                                int p995_8, p999_8;
                                StretchHist8(raw, 4, pixels, hist8, grayOut, out p995_8, out p999_8);
                                aeP995 = p995_8 * 4;
                                aeP999 = p999_8 * 4;
                            }
                        }

                        if (deFlicker)
                        {
                            if (mean10 > peak) peak = mean10;
                            else peak = peak * 0.92;
                            if (peak < 4.0) peak = 4.0;
                            if (mean10 < peak * 0.50)
                            {
                                continue;
                            }
                        }

                        // Deadband-stabilized highlight-aware AE: keeps p995 in [420..680] & p999 <= 900 with zero flicker
                        if (expCtrl != null && curExpT >= 0 && aeP995 >= 0 && (now - lastAeAdjust).TotalMilliseconds >= 450.0)
                        {
                            bool overExp = (aeP995 > 680) || (aeP999 > 900);
                            bool underExp = (!overExp) && (aeP995 < 420) && (curExpT < aeMaxT);
                            if (overExp || underExp)
                            {
                                double ratio;
                                if (aeP999 > 900)
                                {
                                    double r1 = 540.0 / Math.Max(30.0, aeP995);
                                    double r2 = 760.0 / Math.Max(1.0, aeP999);
                                    ratio = Math.Min(Math.Sqrt(r1), r2);
                                }
                                else
                                {
                                    ratio = Math.Sqrt(540.0 / Math.Max(30.0, aeP995));
                                }
                                if (ratio < 0.65) ratio = 0.65;
                                if (ratio > 1.32) ratio = 1.32;
                                long nextT = (long)Math.Round(curExpT * ratio);
                                if (nextT < aeMinT) nextT = aeMinT;
                                if (nextT > aeMaxT) nextT = aeMaxT;
                                nextT = expMinT + ((nextT - expMinT) / expStepT) * expStepT;
                                long minDelta = Math.Max(expStepT, Math.Max(6L, curExpT / 25L));
                                if (Math.Abs(nextT - curExpT) >= minDelta)
                                {
                                    try
                                    {
                                        AwaitAct(expCtrl.SetValueAsync(TimeSpan.FromTicks(nextT)));
                                        curExpT = nextT;
                                        lastAeAdjust = now;
                                        if (ratio < 1.0 && peak > mean10) peak = mean10;
                                    }
                                    catch { }
                                }
                            }
                        }

                        uint flags = (isShared ? 1u : 0u) | (bitCode << 1) | (torchSupported ? 32u : 0u);
                        WriteUInt32LE(header, 4, (uint)w);
                        WriteUInt32LE(header, 8, (uint)h);
                        WriteUInt32LE(header, 12, flags);
                        WriteUInt32LE(header, 16, (uint)Math.Max(0, mean10));

                        try
                        {
                            stdout.Write(header, 0, 20);
                            stdout.Write(grayOut, 0, pixels);
                            stdout.Flush();
                        }
                        catch
                        {
                            _stop = true;
                            break;
                        }
                        lastEmit = DateTime.UtcNow;
                        emittedCount++;
                        if (maxFrames > 0 && emittedCount >= maxFrames)
                        {
                            _stop = true;
                            break;
                        }
                    }
                }
            }
            finally
            {
                if (!isShared && !isColorMode)
                {
                    try
                    {
                        var tc = mc.VideoDeviceController.TorchControl;
                        if (tc != null && tc.Supported) tc.Enabled = false;
                    }
                    catch { }
                    if (!_fastQuit)
                    {
                        try
                        {
                            var exp = mc.VideoDeviceController.ExposureControl;
                            if (exp != null && exp.Supported) AwaitAct(exp.SetAutoAsync(true));
                        }
                        catch { }
                    }
                }
                if (reader != null)
                {
                    try { AwaitAct(reader.StopAsync()); } catch { }
                    try { reader.Dispose(); } catch { }
                }
                try { mc.Dispose(); } catch { }
            }
            return 0;
        }

        private static void ApplyTorch(Windows.Media.Devices.TorchControl tc, int userPct, bool isRealtekScale)
        {
            try
            {
                int pct = Math.Max(0, Math.Min(100, userPct));
                if (pct <= 0)
                {
                    tc.Enabled = false;
                }
                else
                {
                    tc.Enabled = true;
                    if (tc.PowerSupported)
                    {
                        // Realtek DMFT IR PWM spans ~4%..28% (eye-safety ceiling >=28%); map 1..99% smoothly onto active range
                        float hwPct = pct >= 100
                            ? 100f
                            : (isRealtekScale ? (4.0f + pct * 0.25f) : (float)pct);
                        tc.PowerPercent = hwPct;
                    }
                }
            }
            catch { }
        }

        private static void StretchHist8(byte[] raw, int stride, int pixels, int[] hist8, byte[] grayOut, out int p995, out int p999)
        {
            int loCut = pixels / 50;
            int p995Cut = pixels - Math.Max(1, pixels / 200);
            int p998Cut = pixels - Math.Max(1, pixels / 500);
            int p999Cut = pixels - Math.Max(1, pixels / 1000);
            int acc = 0, pLo = 0, p998 = 255;
            p995 = 255; p999 = 255;
            bool gotLo = false, got995 = false, got998 = false;
            for (int b = 0; b < 256; b++)
            {
                acc += hist8[b];
                if (!gotLo && acc >= loCut) { pLo = b; gotLo = true; }
                if (!got995 && acc >= p995Cut) { p995 = b; got995 = true; }
                if (!got998 && acc >= p998Cut) { p998 = b; got998 = true; }
                if (acc >= p999Cut) { p999 = b; break; }
            }
            double span = Math.Max(70.0, Math.Max((p995 - pLo) / 0.72, (p998 - pLo) * 1.10));
            double scale = 255.0 / span;
            for (int i = 0; i < pixels; i++)
            {
                int v = raw[i * stride];
                int g = (int)((v - pLo) * scale);
                if (g < 0) g = 0;
                if (g > 255) g = 255;
                grayOut[i] = (byte)g;
            }
        }

        private static void WriteUInt32LE(byte[] buf, int offset, uint val)
        {
            buf[offset] = (byte)(val & 0xFF);
            buf[offset + 1] = (byte)((val >> 8) & 0xFF);
            buf[offset + 2] = (byte)((val >> 16) & 0xFF);
            buf[offset + 3] = (byte)((val >> 24) & 0xFF);
        }
    }
}
