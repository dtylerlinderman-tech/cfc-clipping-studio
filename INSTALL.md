# Installing CFC Clipping Studio

Clipping Studio runs on your own computer: Windows 10 or 11, or a Mac on macOS 12 or
newer. You don't need a server or an administrator password. It needs about 4 GB of
free space for the app, plus about 2.5 GB for each service you work on.

## 1. Install it

### Windows

1. Open the **Start** menu, type **PowerShell**, and open **Windows PowerShell**.
2. Copy this line, paste it into the blue window (right-click pastes), and press Enter:

   ```powershell
   irm https://raw.githubusercontent.com/dtylerlinderman-tech/cfc-clipping-studio/main/installer/get.ps1 | iex
   ```

3. It shows each step. The first install downloads about 1.5 GB and takes 10 to 20
   minutes.
4. When it finishes, Clipping Studio opens in your browser. You'll find a
   **Clipping Studio** shortcut on the Desktop and in the Start menu. You can close
   the PowerShell window.

### Mac

1. Open **Terminal** (press Cmd+Space, type **Terminal**, press Return).
2. Copy this line, paste it into Terminal, and press Return:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/dtylerlinderman-tech/cfc-clipping-studio/main/installer/get.sh | bash
   ```

3. It shows each step. The first install downloads about 1.5 GB and takes 10 to 20
   minutes.
4. When it finishes, Clipping Studio opens in your browser. You'll find
   **Clipping Studio** on the Desktop, and Spotlight (Cmd+Space) finds it too.

### Or from the ZIP

1. On the repository page, click the green **Code** button, then **Download ZIP**, and
   unzip it (Windows: right-click it, **Extract All**; Mac: double-click it).
2. Double-click **Install on Windows** or **Install on Mac** in the unzipped folder.
   - Windows: if a blue "Windows protected your PC" box appears, click **More info**,
     then **Run anyway**.
   - Mac: if it "can't be opened", open **System Settings → Privacy & Security**,
     scroll down, and click **Open Anyway** next to "Install on Mac".

## 2. Use it

- Open **Clipping Studio** from the shortcut. A small window opens; **leave it open
  while you work**, and close it when you're done. The app itself opens in your
  browser at http://localhost:8765.
- Only your computer can reach it. Nobody else on the network can see your work.
- Everything you make is saved in the **Clipping Studio** folder in your home folder
  (the bottom of the app's page shows exactly where).
- At the AI step, the app asks you to copy a prompt into a new chat in
  [Claude](https://claude.ai), [ChatGPT](https://chatgpt.com) or
  [Gemini](https://gemini.google.com) and paste the reply back. A free or paid account
  with any of them works; pick which one on the page.

## Updating

When there's a new version, a yellow bar at the top of the app says so. Click
**Update now**: the app closes, a window shows the update (a minute or two), and then
it opens again by itself. Your library, settings and anything in progress are kept.
**Check for updates** at the bottom of the page looks straight away.

Running the install line again (or the installer from a new ZIP) also updates it.
The version number is at the bottom of the app's page.

## Uninstalling

Delete these folders, plus the shortcuts:

- **Windows:** `%LOCALAPPDATA%\ClippingStudio`, and the shortcuts on
  the Desktop and in the Start menu.
- **Mac:** `~/Library/Application Support/CFC Clipping Studio`, and
  `~/Applications/Clipping Studio.app`, and the shortcut on the Desktop.

Your library (the **Clipping Studio** folder in your home folder) stays until you
delete it yourself.

## If something goes wrong

- **The install stopped:** the window says which step failed. Usually it's the
  internet connection. Run the installer again; it carries on from where it stopped.
- **"Clipping Studio is already running":** it's open in another window. The browser
  opens the one that's running.
- **A YouTube link won't download:** use **Upload a file** with the service video
  instead.
