# Listen

Read anything on your screen out loud, with as little effort as possible. Highlight text in any app, right-click, and click **Read aloud**. For things you can't highlight, like images, videos, scanned PDFs or apps that block selecting, press a hotkey and drag a box over them.

<p align="center">
  <img src="docs/button.png" alt="The Read aloud button next to a right-click menu"><br><br>
  <img src="docs/player.png" width="560" alt="The floating player">
</p>

## Three ways to start

| What you do | What happens |
|---|---|
| Highlight text, right-click, then **Read aloud** | Reads the highlighted text. The button appears beside the normal right-click menu in any app. |
| Highlight text, then press **Alt+Shift+L** | Same thing, no mouse needed. |
| Press **Alt+Shift+L** with nothing highlighted | The screen freezes. Drag a box over anything, or click a window to read all of it. It reads the moment you let go, using Windows' built-in OCR. |

There's also **Read the clipboard** in the tray menu.

<p align="center">
  <img src="docs/box.png" width="640" alt="Drag a box over any part of the screen">
</p>

## While it reads

- **A small player** floats above the taskbar. It shows the sentence being read and has back/forward a sentence, pause, speed (0.75× to 2×), copy text and stop.
- **The progress bar is a slider:** click or drag it to jump anywhere in the text.
- **No clipped first words:** Bluetooth headphones are woken with inaudible silence while the voice gets ready, so the start is never cut off.
- **It never takes focus.** Keep typing in your app while it reads. Drag the player anywhere; it remembers the spot.
- **Alt+Shift+P** pauses and resumes from any app.

## Voices

- **Natural voices:** Ava, Andrew, Emma, Brian, Aria, Jenny, Guy, Sonia, Ryan, Neerja, Prabhat, Swara, Madhur and Natasha. They come from the same online neural service Edge's Read Aloud uses. Multilingual voices also handle Hindi and other languages in the same text.
- **Speed:** speech starts after about a second, because text is read sentence by sentence while the next ones are prepared in the background.
- **Offline fallback:** without internet it switches to the built-in Windows voices (David, Zira, Mark) automatically. Or choose *Windows voice only* in Settings for fully offline, private reading.

## Privacy

- **OCR runs on your PC.** Screen captures are never uploaded.
- **Natural voices** send the text being read to Microsoft's speech service. Windows voices don't send anything.
- **Highlighted text** is fetched with a quick Ctrl+C. Your clipboard is saved first and restored straight after, and [Clips](https://github.com/rizwanalimondal/clips) is told to ignore that moment.

## Install

Requires Windows 10/11 and [Python 3.10+](https://www.python.org/downloads/).

```powershell
git clone https://github.com/rizwanalimondal/listen.git
cd listen
pip install -r requirements.txt
```

Double-click `Listen.pyw`. It lives in the system tray; turn on **Settings → Start with Windows** so it's always ready.

<p align="center">
  <img src="docs/settings.png" width="400" alt="Settings">
</p>

## Project layout

```
Listen.pyw        entry point
listen/
  app.py          tray, hotkeys, wiring
  selection.py    mouse hook, the Read aloud button, grabbing highlighted text
  snip.py         drag-a-box overlay
  ocr.py          Windows OCR, rebuilt into paragraphs
  speech.py       sentence chunking, natural/offline synthesis, playback
  player.py       the floating player
  settings.py     settings window
  theme.py        themes, accents, stylesheet, icon (shared look with Pomodoro and Clips)
  widgets.py      custom-painted controls
  win32.py        low-level mouse hook, window lookup, synthetic keys, hotkeys
```

## License

[MIT](LICENSE)
