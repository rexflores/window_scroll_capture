from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Tuple

import numpy as np
import pyautogui
import tkinter as tk
from PIL import Image, ImageGrab
from tkinter import filedialog, messagebox, ttk

Rect = Tuple[int, int, int, int]


@dataclass
class CaptureConfig:
    scroll_amount: int = 900
    delay_sec: float = 0.75
    max_frames: int = 35
    min_overlap: int = 80
    max_overlap: int = 500
    stable_threshold: float = 0.995
    stable_limit: int = 3


def _to_gray_array(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L"), dtype=np.int16)


def frame_similarity(image_a: Image.Image, image_b: Image.Image) -> float:
    arr_a = _to_gray_array(image_a)
    arr_b = _to_gray_array(image_b)

    min_h = min(arr_a.shape[0], arr_b.shape[0])
    min_w = min(arr_a.shape[1], arr_b.shape[1])
    arr_a = arr_a[:min_h, :min_w]
    arr_b = arr_b[:min_h, :min_w]

    mean_abs_diff = float(np.mean(np.abs(arr_a - arr_b)))
    return 1.0 - (mean_abs_diff / 255.0)


def find_vertical_overlap(
    previous: Image.Image,
    current: Image.Image,
    min_overlap: int,
    max_overlap: int,
) -> Tuple[int, float]:
    prev = _to_gray_array(previous)
    curr = _to_gray_array(current)

    min_h = min(prev.shape[0], curr.shape[0])
    min_w = min(prev.shape[1], curr.shape[1])
    prev = prev[:min_h, :min_w]
    curr = curr[:min_h, :min_w]

    max_overlap = min(max_overlap, min_h - 5)
    if max_overlap <= min_overlap:
        return 0, float("inf")

    best_overlap = 0
    best_score = float("inf")

    coarse_step = 6
    for overlap in range(min_overlap, max_overlap + 1, coarse_step):
        score = float(np.mean(np.abs(prev[-overlap:, :] - curr[:overlap, :])))
        if score < best_score:
            best_score = score
            best_overlap = overlap

    refine_start = max(min_overlap, best_overlap - coarse_step)
    refine_end = min(max_overlap, best_overlap + coarse_step)

    for overlap in range(refine_start, refine_end + 1):
        score = float(np.mean(np.abs(prev[-overlap:, :] - curr[:overlap, :])))
        if score < best_score:
            best_score = score
            best_overlap = overlap

    return best_overlap, best_score


def stitch_frames(frames: List[Image.Image], config: CaptureConfig) -> Image.Image:
    if not frames:
        raise ValueError("No frames to stitch.")

    stitched_parts: List[Image.Image] = [frames[0].convert("RGB")]
    previous = frames[0]

    for current in frames[1:]:
        overlap, score = find_vertical_overlap(
            previous,
            current,
            min_overlap=config.min_overlap,
            max_overlap=config.max_overlap,
        )

        if overlap > 0 and score < 18.0:
            part = current.crop((0, overlap, current.width, current.height)).convert("RGB")
        else:
            part = current.convert("RGB")

        if part.height > 0:
            stitched_parts.append(part)
        previous = current

    canvas_width = min(part.width for part in stitched_parts)
    canvas_height = sum(part.height for part in stitched_parts)
    stitched = Image.new("RGB", (canvas_width, canvas_height))

    cursor_y = 0
    for part in stitched_parts:
        if part.width != canvas_width:
            part = part.crop((0, 0, canvas_width, part.height))
        stitched.paste(part, (0, cursor_y))
        cursor_y += part.height

    return stitched


class RegionSelector(tk.Toplevel):
    def __init__(self, parent: tk.Tk) -> None:
        super().__init__(parent)
        self.result: Optional[Rect] = None
        self.start_x: Optional[int] = None
        self.start_y: Optional[int] = None
        self.rect_id: Optional[int] = None

        self.configure(bg="black")
        self.attributes("-fullscreen", True)
        self.attributes("-alpha", 0.30)
        self.attributes("-topmost", True)

        self.canvas = tk.Canvas(self, bg="black", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)

        self.canvas.create_text(
            24,
            24,
            anchor="nw",
            fill="white",
            text="Drag to select the capture area. Press Esc to cancel.",
            font=("Segoe UI", 16, "bold"),
        )

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", self._on_cancel)

        self.grab_set()
        self.focus_set()

    def _on_press(self, event: tk.Event) -> None:
        self.start_x = int(event.x_root)
        self.start_y = int(event.y_root)
        if self.rect_id is not None:
            self.canvas.delete(self.rect_id)
        self.rect_id = self.canvas.create_rectangle(
            event.x,
            event.y,
            event.x,
            event.y,
            outline="#00C8FF",
            width=3,
        )

    def _on_drag(self, event: tk.Event) -> None:
        if self.rect_id is None or self.start_x is None or self.start_y is None:
            return
        start_local_x = self.start_x - self.winfo_rootx()
        start_local_y = self.start_y - self.winfo_rooty()
        self.canvas.coords(self.rect_id, start_local_x, start_local_y, event.x, event.y)

    def _on_release(self, event: tk.Event) -> None:
        if self.start_x is None or self.start_y is None:
            self.destroy()
            return

        end_x = int(event.x_root)
        end_y = int(event.y_root)

        left = min(self.start_x, end_x)
        top = min(self.start_y, end_y)
        right = max(self.start_x, end_x)
        bottom = max(self.start_y, end_y)

        if right - left < 40 or bottom - top < 40:
            messagebox.showwarning("Selection Too Small", "Please drag a larger area.")
            return

        self.result = (left, top, right, bottom)
        self.destroy()

    def _on_cancel(self, _event: tk.Event) -> None:
        self.result = None
        self.destroy()


class ScrollShotApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("ScrollShot")
        self.root.geometry("540x420")
        self.root.resizable(False, False)

        self.region: Optional[Rect] = None
        self.stop_event = threading.Event()
        self.worker: Optional[threading.Thread] = None

        self.scroll_amount_var = tk.StringVar(value="900")
        self.delay_var = tk.StringVar(value="0.75")
        self.max_frames_var = tk.StringVar(value="35")

        self.region_var = tk.StringVar(value="No capture area selected")
        self.status_var = tk.StringVar(
            value="Select an area, then start auto capture."
        )

        self._build_ui()

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=16)
        container.pack(fill="both", expand=True)

        title = ttk.Label(container, text="ScrollShot", font=("Segoe UI", 18, "bold"))
        title.pack(anchor="w")

        subtitle = ttk.Label(
            container,
            text="Create long screenshots by auto-scrolling and stitching frames.",
        )
        subtitle.pack(anchor="w", pady=(2, 14))

        region_card = ttk.LabelFrame(container, text="Capture Area", padding=10)
        region_card.pack(fill="x")

        ttk.Label(region_card, textvariable=self.region_var, wraplength=500).pack(
            anchor="w", pady=(0, 8)
        )
        ttk.Button(region_card, text="Select Area", command=self.select_area).pack(anchor="w")

        config_card = ttk.LabelFrame(container, text="Capture Settings", padding=10)
        config_card.pack(fill="x", pady=(12, 0))

        self._add_labeled_entry(config_card, "Scroll Amount", self.scroll_amount_var)
        self._add_labeled_entry(config_card, "Delay (seconds)", self.delay_var)
        self._add_labeled_entry(config_card, "Max Frames", self.max_frames_var)

        button_row = ttk.Frame(container)
        button_row.pack(fill="x", pady=(16, 0))

        self.start_button = ttk.Button(
            button_row,
            text="Start Auto Capture",
            command=self.start_capture,
        )
        self.start_button.pack(side="left")

        self.stop_button = ttk.Button(
            button_row,
            text="Stop",
            command=self.stop_capture,
            state="disabled",
        )
        self.stop_button.pack(side="left", padx=(8, 0))

        tips = ttk.Label(
            container,
            text=(
                "Tip: After clicking Start, move your mouse over the target area and "
                "focus the app you want to capture during the 3-second countdown."
            ),
            wraplength=510,
        )
        tips.pack(anchor="w", pady=(14, 8))

        status = ttk.Label(
            container,
            textvariable=self.status_var,
            foreground="#0B7285",
            wraplength=510,
        )
        status.pack(anchor="w")

    @staticmethod
    def _add_labeled_entry(parent: ttk.Frame, label: str, variable: tk.StringVar) -> None:
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=label, width=18).pack(side="left")
        ttk.Entry(row, textvariable=variable, width=18).pack(side="left")

    def _set_status(self, message: str) -> None:
        self.root.after(0, lambda: self.status_var.set(message))

    def select_area(self) -> None:
        selector = RegionSelector(self.root)
        self.root.wait_window(selector)
        self.region = selector.result

        if self.region is None:
            self.region_var.set("No capture area selected")
            self._set_status("Selection canceled.")
            return

        left, top, right, bottom = self.region
        self.region_var.set(
            f"Selected area: left={left}, top={top}, right={right}, bottom={bottom}"
        )
        self._set_status("Capture area selected.")

    def _read_config(self) -> CaptureConfig:
        try:
            scroll_amount = abs(int(self.scroll_amount_var.get().strip()))
            delay_sec = float(self.delay_var.get().strip())
            max_frames = int(self.max_frames_var.get().strip())
        except ValueError as exc:
            raise ValueError("Invalid capture settings. Check your numeric inputs.") from exc

        if scroll_amount <= 0:
            raise ValueError("Scroll Amount must be greater than 0.")
        if delay_sec <= 0:
            raise ValueError("Delay must be greater than 0.")
        if max_frames < 2:
            raise ValueError("Max Frames must be at least 2.")

        return CaptureConfig(
            scroll_amount=scroll_amount,
            delay_sec=delay_sec,
            max_frames=max_frames,
        )

    def start_capture(self) -> None:
        if self.region is None:
            messagebox.showwarning("No Area Selected", "Please select a capture area first.")
            return

        if self.worker is not None and self.worker.is_alive():
            return

        try:
            config = self._read_config()
        except ValueError as exc:
            messagebox.showerror("Invalid Settings", str(exc))
            return

        self.stop_event.clear()
        self.start_button.config(state="disabled")
        self.stop_button.config(state="normal")

        self.worker = threading.Thread(
            target=self._capture_worker,
            args=(config,),
            daemon=True,
        )
        self.worker.start()

    def stop_capture(self) -> None:
        self.stop_event.set()
        self.stop_button.config(state="disabled")
        self._set_status("Stopping capture after current step...")

    def _capture_worker(self, config: CaptureConfig) -> None:
        try:
            self._set_status(
                "Starting in 3 seconds. Focus the target window and keep mouse over scroll area."
            )

            for seconds_left in range(3, 0, -1):
                if self.stop_event.is_set():
                    self.root.after(0, lambda: self._capture_complete(None, 0, "Capture canceled."))
                    return
                self._set_status(f"Starting in {seconds_left}...")
                time.sleep(1.0)

            assert self.region is not None
            mouse_x, mouse_y = pyautogui.position()
            frames: List[Image.Image] = [ImageGrab.grab(bbox=self.region, all_screens=True)]

            stable_hits = 0
            for step in range(1, config.max_frames):
                if self.stop_event.is_set():
                    break

                pyautogui.scroll(-config.scroll_amount, x=mouse_x, y=mouse_y)
                time.sleep(config.delay_sec)

                next_frame = ImageGrab.grab(bbox=self.region, all_screens=True)
                similarity = frame_similarity(frames[-1], next_frame)
                frames.append(next_frame)

                self._set_status(f"Captured frame {step + 1}/{config.max_frames}")

                if similarity >= config.stable_threshold:
                    stable_hits += 1
                else:
                    stable_hits = 0

                if stable_hits >= config.stable_limit:
                    self._set_status("Reached likely end of content. Stitching...")
                    break

            if not frames:
                self.root.after(0, lambda: self._capture_complete(None, 0, "No frames captured."))
                return

            self._set_status("Stitching frames...")
            stitched = stitch_frames(frames, config)
            self.root.after(0, lambda: self._capture_complete(stitched, len(frames), None))
        except Exception as exc:
            self.root.after(0, lambda: self._capture_complete(None, 0, str(exc)))

    def _capture_complete(
        self,
        image: Optional[Image.Image],
        frame_count: int,
        error: Optional[str],
    ) -> None:
        self.start_button.config(state="normal")
        self.stop_button.config(state="disabled")

        if error is not None:
            self._set_status(error)
            if error != "Capture canceled.":
                messagebox.showerror("Capture Error", error)
            return

        if image is None:
            self._set_status("Capture canceled.")
            return

        default_name = f"scrollshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        file_path = filedialog.asksaveasfilename(
            title="Save Long Screenshot",
            defaultextension=".png",
            initialfile=default_name,
            filetypes=[("PNG Image", "*.png")],
        )

        if not file_path:
            self._set_status("Capture complete, but save was canceled.")
            return

        image.save(file_path, format="PNG")
        self._set_status(f"Saved {frame_count} frames to {file_path}")
        messagebox.showinfo("Done", f"Saved long screenshot to:\n{file_path}")


def main() -> None:
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.05

    root = tk.Tk()
    style = ttk.Style(root)
    if "vista" in style.theme_names():
        style.theme_use("vista")

    ScrollShotApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
