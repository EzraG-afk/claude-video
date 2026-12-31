The prompt shown in the video (https://www.instagram.com/reel/DhOh3o_SzhF/, 0:19 to 0:23), copied word for word:

> Build me a tiny Mac menu-bar app called Jarvis, in Python, in this folder.
>
> While I hold F19\*, record the microphone. When I let go, transcribe it on this Mac with faster-whisper (small.en), send the text to claude -p in this folder, and speak the reply with the Mac's say command.
>
> Register the key as a system hot key (Carbon RegisterEventHotKey) so it needs no Accessibility or Input Monitoring permission. While recording, check the key's real state and stop once it has been up for 0.3 seconds, so the mic can never get stuck on.
>
> Package it as its own app, Jarvis.app, so the Microphone permission belongs to the app and not to Terminal.
>
> Add nothing else. Then tell me how to open it.
>
> \* F19 is my key. Pick any key your keyboard has.

How each Mac part was done on Windows:

| Video (Mac) | This folder (Windows) |
|---|---|
| Menu-bar icon | Icon in the system tray, next to the clock |
| Hold F19 | Tap Ctrl+Space to start, and again to send |
| faster-whisper, small.en | The same |
| `claude -p` in this folder | The same |
| `say` command | Kokoro, a natural voice that runs on the PC |
| Carbon `RegisterEventHotKey` | Windows `RegisterHotKey`, which also needs no special permission |
| Check the key's real state, stop after 0.3 seconds | It stops on the second tap, after 20 seconds if nobody talks, or after 2 minutes at most |
| Not in the video | A full screen with an AI brain that moves with the sound ([orb.py](orb.py)) |
| Jarvis.app | A Jarvis shortcut. Windows has one microphone switch for all desktop apps, so there is no separate permission to own. |
