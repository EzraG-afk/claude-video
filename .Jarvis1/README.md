# Jarvis for Windows

Tap a key, talk, and Claude Code answers out loud while an AI brain moves with the sound. Based on [this reel](https://www.instagram.com/reel/DhOh3o_SzhF/), which builds it for a Mac. [PROMPT.md](PROMPT.md) has the reel's prompt and how each part was done on Windows.

You need Windows 11 (ARM or Intel/AMD), an internet connection, about 2 GB of free space, and a Claude account that includes Claude Code.

## Set it up

Press the **Windows key**, type `PowerShell`, and press **Enter**. Use the normal one, not "Run as administrator". Paste each command below and press **Enter**.

**1. Get Claude Code**

```powershell
irm https://claude.ai/install.ps1 | iex
```

**2. Sign in.** Follow the steps in your browser. When you are back at Claude's prompt, type `/exit` and press **Enter**.

```powershell
& "$env:USERPROFILE\.local\bin\claude.exe"
```

**3. Install Jarvis.** This makes the `.Jarvis1` folder in your user folder and a Jarvis shortcut on your Desktop. It downloads about 1 GB and takes a few minutes. Wait for the green "Done".

```powershell
irm https://raw.githubusercontent.com/EzraG-afk/claude-video/claude/sharp-thompson-w0nfka/.Jarvis1/setup.ps1 | iex
```

**4. Start it.** Double-click **Jarvis** on your Desktop. No window opens. Look for a round icon at the bottom right of the screen, near the clock. If you don't see it, click the small **^** arrow there; you can drag the icon out next to the clock. It is gray while loading and orange when ready.

**5. Say hello.** Tap **Ctrl+Space**. Jarvis's screen opens with a glowing blue brain. Say "What's in this folder?", then tap **Ctrl+Space** again to stop and send. Jarvis thinks (orange), then speaks (gold), and the screen fades away. Tap while Jarvis is speaking to interrupt it and talk again, or click anywhere to hide the screen. If you said something, Jarvis still answers out loud.

**6. Let it work on its own.** Right-click the icon and click **Auto mode**. Without it, Jarvis can answer questions, but most actions that need your approval are refused. With it, Claude Code decides which actions are safe to take without asking, including running commands and changing files. Leave it off until you are comfortable with that.

**7. Make it yours.** Jarvis can use the Claude Code skills you already have. To make a new one, turn on Auto mode and say, for example, "Make me a skill called morning brief that tells me the weather in Chicago and the top news."

## Good to know

- **Changing the keys:** open `.Jarvis1\jarvis.py` in Notepad, change the line `KEY = "ctrl+space"`, save, then quit Jarvis (right-click its icon) and start it again.
- **Sending without the second tap:** in the same file, set `PAUSE_SECONDS` to `1.4` to also send after 1.4 seconds of quiet.
- **Changing the voice:** right-click the icon, open **Voice**, and pick one to hear it. The voices run on your PC. If they ever fail, Jarvis uses the plainer Windows voice.
- **Memory:** Jarvis remembers the conversation until you quit it.
- **Privacy:** your voice is turned into text on your PC. The text goes to Claude, like anything you type in Claude Code, and counts toward your plan's usage. `jarvis.log` keeps the text of the current run.
- **Removing it:** quit Jarvis, delete the Desktop shortcut, and delete the `.Jarvis1` folder in your user folder.

## Give Jarvis its own local branch (optional)

This saves versions of Jarvis on your PC only, so you can undo changes. It never uploads anything.

Install Git, then close PowerShell and open it again:

```powershell
winget install --id Git.Git -e
```

Create the branch, called `jarvis`, and save the first version:

```powershell
cd "$env:USERPROFILE\.Jarvis1"
irm https://raw.githubusercontent.com/EzraG-afk/claude-video/claude/sharp-thompson-w0nfka/.Jarvis1/.gitignore -OutFile .gitignore
git init -b jarvis
git config user.name "Me"
git config user.email "me@localhost"
git add .
git commit -m "My Jarvis"
```

Later, run these from the same folder. To save a new version: `git add .` and then `git commit -m "What I changed"`. To throw away changes since the last save: `git restore .`

Running the install command again replaces Jarvis's program files, so save a version first if you have changed them.

## If something goes wrong

| What happens | What to do |
|---|---|
| It says it heard no sound at all | Open Settings > Privacy & security > Microphone. Turn on "Microphone access" and "Let desktop apps access your microphone". |
| It says "I didn't catch that" | Wait for the blue brain before talking, and check the input under Settings > System > Sound. |
| A message says another app uses the keys | Jarvis may already be running, so check near the clock. Otherwise change the keys as described above. |
| It can't find Claude Code, or Claude Code had a problem | Do steps 1 and 2 again. |
| Anything else | Run `notepad "$env:USERPROFILE\.Jarvis1\jarvis.log"` in PowerShell to see the error. |
