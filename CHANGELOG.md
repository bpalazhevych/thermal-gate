# Changelog

## 0.1.0 (unreleased)

First public version, extracted from a private project. Differences from the private version:

- No third-party dependency; `psutil` is not needed any more.
- Limits are a `Policy` object, and required sensors are configurable.
- A required sensor that disappears during a pause keeps the job paused.
- Several NVIDIA GPUs are supported; the hottest one counts.
- `nvidia-smi` is started by full path.
