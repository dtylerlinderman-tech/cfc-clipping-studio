# Installing CFC Clipping Studio

Clipping Studio runs on your own computer: Windows 10 or 11, or a Mac on macOS 12 or
newer. You don't need a server or an administrator password. It needs about 4 GB of
free space for the app, plus about 2.5 GB for each service you work on.

## 1. Download it

1. Sign in to GitHub with the account the repository was shared with.
2. Open the repository page, click the green **Code** button, then **Download ZIP**.
3. Unzip it. On Windows: right-click the ZIP and choose **Extract All**. On a Mac:
   double-click it.

## 2. Install it

### Windows

1. In the unzipped folder, double-click **Install on Windows**.
2. If a blue "Windows protected your PC" box appears, click **More info**, then
   **Run anyway**. If it asks "Do you want to run this file?", click **Run**.
3. A window shows each step. The first install downloads about 1.5 GB and takes
   10 to 20 minutes.
4. When it finishes, Clipping Studio opens in your browser. You'll find a
   **Clipping Studio** shortcut on the Desktop and in the Start menu.

### Mac

1. In the unzipped folder, double-click **Install on Mac**.
2. If macOS says it "can't be opened" or "can't verify the developer":
   - Click **Done** (or **OK**).
   - Open **System Settings → Privacy & Security**, scroll down, and click
     **Open Anyway** next to "Install on Mac".
   - Or open **Terminal**, type `bash ` (with a space after it), drag
     **Install on Mac** into the Terminal window, and press Return.
3. A Terminal window shows each step. The first install downloads about 1.5 GB and
   takes 10 to 20 minutes.
4. When it finishes, Clipping Studio opens in your browser. You'll find
   **Clipping Studio** on the Desktop, and Spotlight (Cmd+Space) finds it too.

## 3. Use it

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

When there's a new version, download the ZIP again (step 1), unzip it, and run the
installer again. It replaces the app and keeps your library and settings. Updates take
a minute or two. The version number is at the bottom of the app's page.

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
