# Jarvis

A tiny Mac menu-bar app. Hold a key, talk, let go, and Claude Code answers out loud. Built from the prompt in [this reel](https://www.instagram.com/reel/DhOh3o_SzhF/), copied into [PROMPT.md](PROMPT.md).

You need a Mac, an internet connection, about 2 GB of free space, and a Claude account that includes Claude Code.

## Set it up

The steps match the eight in the video. To open Terminal, press Command+Space, type `Terminal`, and press Return. Paste each command and press Return.

**1. Get Claude Code**

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

**2. Sign in.** Close Terminal, open it again, and run the command below. Follow the sign-in steps in your browser, then type `/exit`.

```bash
claude
```

**3. Give it a home.** This downloads the project and copies Jarvis into your home folder. If a window offers to install Apple's Command Line Tools, click Install, wait for it to finish, and paste the command again.

```bash
git clone https://github.com/EzraG-afk/claude-video.git ~/claude-video && cp -R ~/claude-video/.Jarvis1 ~/
```

**4. Build it.** The video has Claude write the app here. That is already done, so this only assembles it. It downloads about 1 GB and takes a few minutes.

```bash
bash ~/.Jarvis1/setup.sh
```

**5. Let it hear you.** Open Jarvis, and click **Allow** when it asks for the microphone.

```bash
open ~/.Jarvis1/Jarvis.app
```

An hourglass appears at the top right of the screen, near the clock. When it becomes a microphone, Jarvis is ready.

**6. Say hello.** Hold **Control+Option+J**, say "What's in this folder?", and let go. The icon turns red while it records, then Jarvis thinks and speaks. Pressing the keys again interrupts it.

**7. Let it work on its own.** Click the icon and tick **Auto mode**. Without it, Jarvis can answer questions, but most actions that need your approval are refused. With it, Claude Code decides which actions are safe to take without asking, including running commands and changing files. Leave it off until you are comfortable with that.

**8. Make it yours.** Jarvis can use the Claude Code skills you already have. To make a new one, turn on Auto mode and say, for example, "Make me a skill called morning brief that tells me the weather in Chicago and the top news."

## Good to know

- **Finding the folder:** names that start with a dot are hidden. In Finder, press Command+Shift+Period to show them. You can drag Jarvis.app onto the Dock, but keep the app itself inside this folder.
- **Changing the key:** the video uses F19, which most keyboards lack. Open `jarvis.py`, change the line `KEY = "control+option+j"`, then quit and reopen Jarvis.
- **Memory:** Jarvis remembers the conversation until you quit it.
- **Privacy:** your voice is turned into text on your Mac. The text goes to Claude, like anything you type in Claude Code, and counts toward your plan's usage. `jarvis.log` keeps the text of the current run.
- **Removing it:** quit Jarvis, then run `rm -rf ~/.Jarvis1`.

## If something goes wrong

| What you see | What to do |
|---|---|
| It says it needs the microphone | System Settings > Privacy & Security > Microphone, turn on Jarvis, then reopen it. |
| It says "I didn't catch that" | Hold the keys for the whole sentence, and check the input under System Settings > Sound > Input. |
| A warning sign in the menu bar | Click it to read why. Usually another app uses the same keys, so change `KEY`. |
| Nothing appears in the menu bar | On a crowded menu bar, icons can hide behind the camera notch. Quit another menu-bar app. |
| Anything else | Run `cat ~/.Jarvis1/jarvis.log` to see the error. |
