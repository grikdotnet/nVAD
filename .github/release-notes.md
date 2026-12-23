## Install

Download the file for your system and unpack it:

| System | File |
|---|---|
| macOS, Apple Silicon (M1 and later) | `nvad-macos-arm64.tar.gz` |
| macOS, Intel | `nvad-macos-x86_64.tar.gz` |
| Windows, x86_64 | `nvad-windows-x86_64.zip` |
| Linux, x86_64 | `nvad-linux-x86_64.tar.gz` |
| Linux, ARM64 | `nvad-linux-arm64.tar.gz` |

The programs are not signed, so macOS and Windows can block a downloaded copy.
Unlock the program once after you unpack it. Linux needs no unlocking.

### Unlock on macOS

Run this command in Terminal. Replace `~/path` with the folder where you unpacked the file:

```sh
xattr -d com.apple.quarantine ~/path/nvad-macos-arm64/nvad
```

On an Intel Mac, the folder is `nvad-macos-x86_64`.
The message `No such xattr` means that the program is not locked.

### Unlock on Windows

Run this command in PowerShell. Replace `C:\path` with the folder where you unpacked the file:

```powershell
Unblock-File C:\path\nvad-windows-x86_64\nvad.exe
```

Or without PowerShell: right-click `nvad.exe`, select **Properties**, select **Unblock**
at the bottom of the **General** tab, and select **OK**. If there is no **Unblock** option, the
program is not locked.

If Windows still shows "Windows protected your PC", select **More info**, then **Run anyway**.

### Run

In the unpacked folder:

```sh
./nvad recording.wav
```

On Windows:

```powershell
.\nvad.exe recording.wav
```
