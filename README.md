# ClippO

English · [Deutsch](README.de.md)

ClippO is a floating desktop widget for compressing screenshots, images and PDFs on Windows and Linux. Drop a file onto the widget or paste a screenshot with **Ctrl + V**. Drop a WAV recording to convert it to MP3. ClippO shows the original size, output size and savings. Files are processed locally.

## Install

**Omarchy / Arch Linux (x86-64)** · Install `base-devel`, then run `cd packaging/arch && makepkg -si` as your regular user from the repository checkout. Run `clippo-omarchy-install` once to enable the native Omarchy bar widget. It opens as an anchored Quickshell panel, follows the active Omarchy theme live, and persists across workspaces. The app launcher and `clippo panel` toggle the same panel.

Choose a package from [GitHub Releases](https://github.com/Hubertoink/ClippO/releases/latest).

| Platform | Download | How to start |
| --- | --- | --- |
| Windows x64 | `*-setup.exe` | Run the installer for your Windows account. |
| Windows x64, portable | `*-portable.zip` | Extract the whole archive and run `clippo.exe` next to `resources`. |
| Omarchy Quattro / Arch Linux, x86-64 | [Arch package](https://github.com/Hubertoink/ClippO/releases/tag/v0.11.2) | Run `sudo pacman -U ./clippo-0.11.2-1-x86_64.pkg.tar.zst` and open **ClippO** in the app launcher. |
| Ubuntu 24.04 LTS, x86-64 | `*_amd64.deb` | In the download folder, run `sudo apt install ./ClippO_0.11.3_amd64.deb`. Open **ClippO** from the application menu. |

The Windows widget installer and portable ZIP require the Microsoft Edge WebView2 Runtime. On Ubuntu, APT installs the runtime dependencies, including WebKitGTK, ImageMagick, qpdf and Ghostscript.

**Windows x64 without WebView2** · Run `ClippO_0.11.3_windows-amd64-browser.exe` to open ClippO in your default browser. The launcher runs without a console and exits eight seconds after the last ClippO tab closes. This portable edition serves the embedded interface at `http://127.0.0.1:1420/` and needs no installation or admin rights. It supports local image and PDF compression and the Vault. The Vault also needs HTTPS access to `vault.dashbohub.de`. Choose **Vault → Pair PC** on the existing device, then **Vault → Join vault** in the browser. Use the same browser profile on subsequent launches to keep your pairing and pending uploads. The tray, automatic screenshot detection and WAV conversion are desktop widget features.

ClippO starts in German on German-language systems and in English elsewhere. Choose **Preferences → General → Language → English** to switch immediately. In German, choose **Einstellungen → Allgemein → Sprache → English**. Your selection is saved for the next launch.

## Share files between two PCs

Open **Vault** from the desktop widget. On the first PC, select **Create vault**, enter the host's setup code and click **Pair PC**. On the second PC, select **Join vault** and type the eight-character code shown on the first PC. It expires after ten minutes.

Drop images or documents on the **Vault** target, right-click a screenshot in the fan and choose **Add to vault**, or share a processed result from **Quick actions**. The second PC can copy the file, save it to Downloads or drag it out using the grip. Automatic sharing of detected screenshots (including clipboard images on Windows) is opt-in. Pending transfers survive restarts. The relay holds end-to-end encrypted files for 24 hours after upload, up to 100 MB per file and 1 GB per vault.

## Use the widget

Click another window to fold the open top-edge widget back into its teardrop, including from Preferences or the Vault.

- Press **Ctrl + Shift + O** to show or hide ClippO. **Ctrl + O** opens a file picker. The tray menu can reopen or quit the app.
- On Omarchy, click the ClippO bar icon to open its native panel. You can drop files directly on the bar icon or inside the open panel. The gear opens panel settings for the 1 MB target, metadata and save location; these preferences persist with the shell. The result is saved as a conflict-free `<name>-clippo.<ext>` beside the source. On other desktops, enable **Preferences → Appearance → Top-edge teardrop** to dock ClippO at the top center of the current screen.
- With the top-edge teardrop collapsed, automatic clipboard compression shows the savings in the tab for 2.2 seconds. For manually detected screenshots, click **Compress?** in the tab. Click the percentage to open the result.
- Open the teardrop to see up to six recent screenshots from this session. The newest screenshot appears at the far left. Hover over a photo to enlarge it, click to open it in your default image viewer, or drag it into a document or folder as a full-resolution PNG. The fan is on by default. Turn it off under **Preferences → Appearance → Screenshot fan in the teardrop** to clear its history.
- Drop a PNG, JPEG, WebP, AVIF, HEIC or PDF to compress it. When dropping images, you can also resize or convert them. The resize preview shows the original and target width and height for each image.
- Drop or browse for a mono or stereo WAV file to convert it locally to MP3. Choose **Save copy** to save `<name>-clippo.mp3` beside the WAV. Balanced uses a target bitrate of 192 kbit/s, Smart 256 and Maximum 96. Set a custom bitrate under **Preferences → Compression**. A file-size limit can lower the bitrate. The decoder accepts PCM WAV and 32-bit IEEE float WAV at 8–384 kHz. WAV-specific metadata is not transferred.
- Choose **Balanced**, **Smart**, **Maximum** or **Custom**. Enable **Under 1 MB** to target 999,999 bytes. ClippO reports the actual output size when it finishes.
- Save a copy next to the original, set an auto-save folder or copy the result to the clipboard. Click **Saved to** to open the file manager. You can replace the original when the output is smaller and has the same format.
- On Windows, ClippO can detect clipboard screenshots, prepare an Outlook draft and copy a file for Teams. On Linux, paste a clipboard image or a copied file with **Ctrl + V**. Folder detection watches the **Screenshots** subfolder in your Pictures directory.
- Linux window positioning, global shortcuts, clipboard access and tray visibility depend on the desktop session. If the shortcut is unavailable, launch ClippO again from the application menu to show the existing window.

## Updates

ClippO checks for a newer stable release on startup. Choose **Download** to fetch and verify the signed update, then **Install** when your compression job is finished. On Ubuntu, approve the package installation and restart ClippO when prompted. **Later** dismisses the notice until the next launch. Portable Windows builds link to the release ZIP. Windows versions before 0.4.0 need one manual upgrade.

## Build from source

ClippO uses Rust, Tauri 2, React and TypeScript. Frontend development requires Node.js 22.12 or newer. Run `npm ci` first.

| Command | Purpose |
| --- | --- |
| `npm run dev` | Start the browser preview. |
| `.\scripts\package-browser.ps1` | Build the portable browser edition in `release/`. The build machine also needs Go for Windows x64. |
| `npm run build` | Type-check and build the frontend. |
| `npm run desktop` / `npm run desktop:build` | Run or package the Windows app with MSVC, Visual Studio C++ Build Tools and the Windows SDK. The script downloads checksum-verified Windows codecs. |
| `npm run tauri -- dev` / `npm run tauri -- build --bundles deb` | Run or package the native Ubuntu app. Install the build dependencies listed in the [Linux workflow](.github/workflows/linux-package.yml). |
| `cargo test --locked --manifest-path src-tauri/Cargo.toml` | Test resizing, original-file replacement and conflict-free copy names. On Windows, `scripts/desktop.ps1 test` also configures the build environment. |

The Linux workflow builds the Debian package, installs it with APT and starts the packaged widget on a virtual X11 display. It pastes PNG, PDF and WAV files and checks their outputs. The codec regression test independently decodes the generated MP3 audio.

### Publish updates

Build the Windows installer with `TAURI_SIGNING_PRIVATE_KEY` pointing to the private key matching the public key in `src-tauri/tauri.conf.json`. Keep a secure backup of that key. Download the tested Linux package into `release/` and sign it with the same key. From PowerShell in the project directory:

```powershell
$version = (Get-Content src-tauri/tauri.conf.json -Raw | ConvertFrom-Json).version
$keyPath = Join-Path $env:LOCALAPPDATA 'ClippO/signing/updater.key'
$env:TAURI_SIGNING_PRIVATE_KEY = $keyPath
.\scripts\desktop.ps1 build
$env:TAURI_SIGNING_PRIVATE_KEY = $null
$deb = "release/ClippO_${version}_amd64.deb"
npm exec -- tauri signer sign -f $keyPath --app-version $version $deb
.\scripts\package-release.ps1 -Signed -LinuxPackage $deb
```

Publish the installer, portable ZIP, Debian package, Arch package, both updater signatures and the combined `latest.json` in one release tagged `v<version>`. Mark the release as latest once all seven assets are present. [Tauri updater](https://v2.tauri.app/plugin/updater/)

## Implementation

The React widget sends file paths to background Rust workers. Each job works on a private copy. Image processing uses image-rs, mozjpeg, oxipng, libwebp and ImageMagick. Audio conversion streams WAV samples through the bundled [LAME MP3 encoder](https://lame.sourceforge.io/). The PDF pipeline uses lopdf and qpdf, with Ghostscript for downsampling suitable documents. Signed and encrypted PDFs are rejected. Already optimized files may show 0% savings. The input limit is 256 MiB per file.

New copies receive a unique name. Before replacing an original, ClippO checks its contents against the input used for compression. Temporary results stay in the app cache for clipboard and attachment actions. Startup cleanup removes result directories older than 24 hours.

## License

ClippO is released under the [MIT License](LICENSE). Its libraries, fonts and compression tools retain their respective licenses.
