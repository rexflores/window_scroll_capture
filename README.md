# ScrollShot (Windows EXE)

ScrollShot is a Windows desktop app that captures long or scrolling screenshots from any scrollable area.

## Features

- Drag-to-select capture area
- Automatic scrolling capture
- Smart frame stitching with overlap detection
- End-of-page detection (auto-stop)
- Save as PNG

## Quick Start (Development)

1. Create and activate your Python environment.
2. Install dependencies:

   ```powershell
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Run the app:

   ```powershell
   .venv\Scripts\python.exe src\scrollshot_app.py
   ```

## Build EXE

Use the included PowerShell script:

```powershell
./build_exe.ps1
```

The EXE will be generated at:

- `dist/ScrollShot.exe`

## How To Capture

1. Open the page/window you want to capture.
2. In ScrollShot, click **Select Area** and drag over the scrollable content.
3. Adjust scroll amount, delay, and max frames if needed.
4. Move your mouse over the target scroll area.
5. Click **Start Auto Capture**.
6. During the 3-second countdown, focus the target app.
7. Wait for capture and stitching to complete, then choose where to save the PNG.

## Tips

- Increase **Delay** if target content loads slowly.
- Decrease **Scroll Amount** if stitching shows jumps.
- Keep the target content width fixed while capturing.
