# WP-05 — Video encoder (ffmpeg pipe)

**Wave 1 · needs WP-00 · used by WP-16, WP-18**

## Goal
Stream RGB frames into ffmpeg and get a web-friendly H.264 MP4; probe finished videos in tests.

## Files you own
`src/gpxflyover/video/encoder.py`, `tests/test_encoder.py`

## Behaviour
* `ffmpeg_exe()`: `shutil.which("ffmpeg")` (Homebrew ffmpeg 9.1 is on this Mac) else `imageio_ffmpeg.get_ffmpeg_exe()`.
* `build_ffmpeg_cmd(...)` returns:
  ```
  [exe, "-hide_banner", "-loglevel", "error", "-y",
   "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
   "-an", "-c:v", codec, *codec_args, "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_path)]
  ```
  `libx264` → `["-preset", preset, "-crf", str(crf)]`;
  `h264_videotoolbox` → `["-b:v", f"{max(4, round(w * h * fps / 1_000_000 * 0.25))}M"]` (≈ 16M at 1080p30).
  Odd width/height, fps < 1 or an unknown codec → `ValueError`.
* `FfmpegWriter`:
  * `__init__` creates the parent folder and starts `subprocess.Popen(cmd, stdin=PIPE, stdout=DEVNULL,
    stderr=<log file>)`. The log goes to `log_path`, or a `tempfile.NamedTemporaryFile` you clean up. Never use
    `stderr=PIPE` without reading it: a full pipe deadlocks ffmpeg.
  * `write(frame)`: PIL image → `convert("RGB")` → `np.asarray`; ndarray must be uint8 with shape `(h, w, 3)`, else
    `ValueError`; `stdin.write(arr.tobytes())`; `BrokenPipeError` → `EncoderError(<last 2,000 chars of the log>)`.
  * `close()`: idempotent; closes stdin, `wait()`; non-zero exit → `EncoderError` with the log tail.
  * `__exit__` with an exception: kill ffmpeg, delete the partial output, let the exception propagate.
    Without one: `close()`.
  * `frames_written` counts successful writes.
* `probe_video(path)`: `n, secs = imageio_ffmpeg.count_frames_and_secs(str(path))`; metadata from the first item of
  `imageio_ffmpeg.read_frames(str(path))` (`meta["size"]`, `meta["fps"]`); close the generator. Returns
  `{"width", "height", "fps", "n_frames", "duration_s"}` as floats.

## Tests (`tests/test_encoder.py`)
* 30 gradient frames, 64×48, 10 fps → `probe_video`: width 64, height 48, n_frames 30, fps 10, duration 3.0 ± 0.15.
* PIL images are accepted; context-manager form produces the file; `frames_written == 30`.
* Odd size → `ValueError`; wrong frame shape → `ValueError`; codec "nope" → `ValueError`.
* ffmpeg failure: `preset="not-a-preset"` → `EncoderError` by `close()` at the latest, with a non-empty message.
* An exception inside `with FfmpegWriter(...)` leaves no output file behind.
* `h264_videotoolbox` round trip marked `@pytest.mark.slow`, skipped unless `ffmpeg -hide_banner -encoders` lists it.

## Verify
```bash
uv run --frozen pytest tests/test_encoder.py -q
uv run --frozen ruff check src/gpxflyover/video tests/test_encoder.py
```
