param(
    [Parameter(Mandatory)]
    [ValidateSet('listen', 'focus', 'focus-fullscreen', 'sleep', 'shutdown', 'list-services')]
    [string]$Action,
    [string]$AudioFile
)

$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath (Join-Path $PSScriptRoot '..')).FullName

if ($Action -eq 'listen') {
    Add-Type -AssemblyName System.Speech
    $recognizer = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
        Where-Object { $_.Culture.TwoLetterISOLanguageName -eq 'en' } |
        Select-Object -First 1
    if (-not $recognizer) { throw 'Install an English Windows speech recognition pack to use the Vesper wake phrase.' }

    $speech = New-Object System.Speech.Recognition.SpeechRecognitionEngine($recognizer)
    try {
        $phrase = New-Object System.Speech.Recognition.GrammarBuilder
        $phrase.Culture = $recognizer.Culture
        $phrases = New-Object System.Speech.Recognition.Choices
        $phrases.Add([string[]]@('wake up', "wake up vesper daddy's home"))
        $phrase.Append($phrases)
        $wakeGrammar = New-Object System.Speech.Recognition.Grammar($phrase)
        $wakeGrammar.Name = 'VesperWake'
        $speech.LoadGrammar($wakeGrammar)
        # Let ordinary speech compete with the wake grammar so the recognizer
        # can reject an unrelated utterance instead of forcing a wake match.
        $speech.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
        if ($AudioFile) {
            $speech.SetInputToWaveFile($AudioFile)
        } else {
            $speech.SetInputToDefaultAudioDevice()
        }
        $speech.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(500)
        $speech.EndSilenceTimeoutAmbiguous = [TimeSpan]::FromMilliseconds(650)
        Register-ObjectEvent $speech SpeechRecognized -SourceIdentifier VesperSpeech | Out-Null
        Register-ObjectEvent $speech RecognizeCompleted -SourceIdentifier VesperSpeechDone | Out-Null
        if ($env:VESPER_WAKE_DEBUG -eq '1') {
            Register-ObjectEvent $speech AudioSignalProblemOccurred -SourceIdentifier VesperMicSignal | Out-Null
            Register-ObjectEvent $speech SpeechRecognitionRejected -SourceIdentifier VesperSpeechRejected | Out-Null
        }
        $speech.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple)
        [Console]::WriteLine('ready')
        while ($true) {
            $event = Wait-Event
            Remove-Event -EventIdentifier $event.EventIdentifier
            if ($event.SourceIdentifier -eq 'VesperSpeechDone') {
                if ($AudioFile -and -not $event.SourceEventArgs.Error) { break }
                throw "Microphone recognition stopped: $($event.SourceEventArgs.Error)"
            }
            if ($event.SourceIdentifier -eq 'VesperMicSignal') {
                [Console]::WriteLine("mic signal $($event.SourceEventArgs.AudioSignalProblem)")
            }
            if ($event.SourceIdentifier -eq 'VesperSpeechRejected') {
                [Console]::WriteLine("rejected $($event.SourceEventArgs.Result.Confidence)")
            }
            if ($event.SourceIdentifier -ne 'VesperSpeech') { continue }
            $result = $event.SourceEventArgs.Result
            if ($env:VESPER_WAKE_DEBUG -eq '1') {
                [Console]::WriteLine("confidence $($result.Confidence) $($result.Grammar.Name)")
            }
            $recognized = ($result.Text.ToLowerInvariant() -replace "[^a-z ]", '').Trim()
            if ($result.Confidence -ge 0.65 -and
                $recognized -in @('wake up', 'wake up vesper daddys home')) {
                [Console]::WriteLine('wake')
            }
        }
    } finally {
        $speech.Dispose()
    }
    exit
}

if ($Action -in 'focus', 'focus-fullscreen') {
    $standardProfile = Join-Path $env:LOCALAPPDATA 'Google\Chrome\User Data'
    $standardProfilePattern = [regex]::Escape($standardProfile)
    $chrome = Get-CimInstance Win32_Process -Filter "Name = 'chrome.exe'" |
        Where-Object {
            $_.CommandLine -and $_.CommandLine -notmatch '--type=' -and
            ($_.CommandLine -notmatch '--user-data-dir=' -or $_.CommandLine -match "--user-data-dir=`"?$standardProfilePattern(?:`"|\s|$)")
        }
    if (-not $chrome) { exit 2 }

    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
    Add-Type @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class VesperWindow {
    private delegate bool EnumCallback(IntPtr window, IntPtr data);
    [DllImport("user32.dll")] private static extern bool EnumWindows(EnumCallback callback, IntPtr data);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetClassName(IntPtr window, StringBuilder name, int count);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr window, int command);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] private static extern bool GetWindowRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")] private static extern IntPtr MonitorFromWindow(IntPtr window, uint flags);
    [DllImport("user32.dll", CharSet = CharSet.Auto)]
    private static extern bool GetMonitorInfo(IntPtr monitor, ref MonitorInfo info);
    [DllImport("user32.dll")] public static extern void keybd_event(byte key, byte scan, uint flags, UIntPtr extra);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr window,
        IntPtr after, int x, int y, int width, int height, uint flags);

    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int Left, Top, Right, Bottom; }

    [StructLayout(LayoutKind.Sequential)]
    private struct MonitorInfo { public int Size; public Rect Screen, Work; public uint Flags; }

    public static bool IsFullscreen(IntPtr window) {
        var info = new MonitorInfo { Size = Marshal.SizeOf(typeof(MonitorInfo)) };
        Rect bounds;
        return GetWindowRect(window, out bounds) &&
            GetMonitorInfo(MonitorFromWindow(window, 2), ref info) &&
            bounds.Left == info.Screen.Left && bounds.Top == info.Screen.Top &&
            bounds.Right == info.Screen.Right && bounds.Bottom == info.Screen.Bottom;
    }

    public static IntPtr[] ChromeWindows(uint[] pids) {
        var result = new List<IntPtr>();
        EnumWindows(delegate(IntPtr handle, IntPtr ignored) {
            uint pid;
            GetWindowThreadProcessId(handle, out pid);
            if (!IsWindowVisible(handle) || Array.IndexOf(pids, pid) < 0) return true;
            var name = new StringBuilder(64);
            GetClassName(handle, name, name.Capacity);
            if (name.ToString() == "Chrome_WidgetWin_1") result.Add(handle);
            return true;
        }, IntPtr.Zero);
        return result.ToArray();
    }
}
'@
    $handle = [IntPtr]::Zero
    $tabKind = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::TabItem)
    foreach ($candidate in [VesperWindow]::ChromeWindows([uint32[]]@($chrome.ProcessId))) {
        try {
            $window = [System.Windows.Automation.AutomationElement]::FromHandle($candidate)
            if ($window.Current.Name -like 'VESPER - *') {
                $handle = $candidate
                break
            }
            $tabs = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants, $tabKind)
            # Chrome may append memory usage or a tab status to the accessible name.
            $tab = $tabs | Where-Object { $_.Current.Name -match '^VESPER(?:$| - )' } | Select-Object -First 1
            if (-not $tab) { continue }
            $selection = $tab.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)
            $selection.Select()
            $handle = $candidate
            break
        } catch [System.Windows.Automation.ElementNotAvailableException] {
            continue
        } catch [System.InvalidOperationException] {
            continue
        }
    }
    if ($handle -eq [IntPtr]::Zero) { exit 2 }

    if ([VesperWindow]::IsIconic($handle)) {
        [void][VesperWindow]::ShowWindowAsync($handle, 9)
    }
    if (-not [VesperWindow]::SetForegroundWindow($handle)) {
        # Windows may reserve keyboard focus for the current app. Raise Vesper
        # visibly in that case and immediately clear its always-on-top flag.
        [void][VesperWindow]::SetWindowPos($handle, [IntPtr](-1), 0, 0, 0, 0, 0x53)
        [void][VesperWindow]::SetWindowPos($handle, [IntPtr](-2), 0, 0, 0, 0, 0x53)
    }
    if ($Action -eq 'focus-fullscreen') {
        for ($attempt = 0; $attempt -lt 10; $attempt++) {
            if ([VesperWindow]::GetForegroundWindow() -eq $handle) { break }
            [void][VesperWindow]::SetForegroundWindow($handle)
            Start-Sleep -Milliseconds 75
        }
        if ([VesperWindow]::GetForegroundWindow() -ne $handle) { exit 3 }
        if (-not [VesperWindow]::IsFullscreen($handle)) {
            # F11 is a toggle, so only send it when Chrome is windowed.
            [VesperWindow]::keybd_event(0x7A, 0, 0, [UIntPtr]::Zero)
            [VesperWindow]::keybd_event(0x7A, 0, 2, [UIntPtr]::Zero)
            for ($attempt = 0; $attempt -lt 15; $attempt++) {
                Start-Sleep -Milliseconds 75
                if ([VesperWindow]::IsFullscreen($handle)) { exit 0 }
            }
            exit 3
        }
    }
    exit
}

# Service roots are identified by this checkout's script/interpreter paths.
# Port numbers alone cannot distinguish Vesper from another local app.
$rootPattern = [regex]::Escape("$root\")
$services = Get-CimInstance Win32_Process | Where-Object {
    $command = $_.CommandLine
    ($_.Name -match '^pythonw?\.exe$' -and (
        ($command -match "(?:^|\s|`")$rootPattern(?:vesper(?:_bridge)?|jarvis_server|stream_server|call_audio_bridge|atlas_server)\.py(?:`"|\s|$)") -or
        ($_.ExecutablePath -like "$root\*" -and $command -match '\b(?:jarvis_server\.py|stream_server\.py|call_audio_bridge\.py|atlas_server\.py|atlas_server:app)\b|\bvesper\.py\b.*\s--ui-backend\b') -or
        ($_.ExecutablePath -like "$root\gateway\*" -and $command -match '\bapp\.main:app\b')
    )) -or
    ($_.Name -eq 'node.exe' -and $command -match "$([regex]::Escape("$root\v\server.js"))(?:`"|\s|$)") -or
    ($_.Name -eq 'cmd.exe' -and $command -match "$rootPattern\.automation\\openhands`"?.*run dev") -or
    ($_.Name -eq 'temporal.exe' -and $command -match [regex]::Escape((Join-Path $root 'runtime\vesper-temporal.db')))
}

if ($Action -eq 'list-services') {
    $services | Select-Object Name, ProcessId
    exit
}

if ($Action -eq 'sleep') {
    $services = $services | Where-Object {
        $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -match '\bvesper\.py\b.*\s--ui-backend\b'
    }
}

$compose = Join-Path $root '.automation\activepieces\docker-compose.yml'
$docker = Get-Command docker.exe -ErrorAction SilentlyContinue
$failed = @()
if ($Action -eq 'shutdown' -and (Test-Path -LiteralPath $compose) -and $docker) {
    # A stopped Docker engine has no running Compose project to stop.
    & cmd.exe /d /c 'docker info --format "{{.ServerVersion}}" 2>nul' | Out-Null
    if ($LASTEXITCODE -eq 0) {
        & $docker.Source compose -p vesper-activepieces -f $compose stop
        if ($LASTEXITCODE -ne 0) { $failed += 'Vesper Activepieces' }
    }
}

foreach ($service in $services) {
    if (-not (Get-Process -Id $service.ProcessId -ErrorAction SilentlyContinue)) { continue }
    & taskkill.exe /PID $service.ProcessId /T /F | Out-Null
    if ($LASTEXITCODE -ne 0 -and (Get-Process -Id $service.ProcessId -ErrorAction SilentlyContinue)) {
        $failed += "$($service.Name) (PID $($service.ProcessId))"
    }
}
if ($failed) { throw "Could not stop $($failed -join ', ')." }
