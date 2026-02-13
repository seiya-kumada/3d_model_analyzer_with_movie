# Changelog

## 2026-02-13

### Added
- Added `src/make_movie.py` implementing STL load -> one-loop rotation -> MP4 render flow.
- Added repository rules in `AGENTS.md` (Japanese).
- Added implementation history and setup notes to `README.md`.
- Expanded camera motion to a three-stage loop: Y-axis 1 turn, then X-axis 1 turn, then Z-axis 1 turn.
- Added internal frame generation/render separation in `src/make_movie.py` via `_camera_pose_sequence` and `_render_sequence`.

### Changed
- Pinned project Python to `==3.12.3` in `pyproject.toml` and aligned `.python-version` via `uv python pin`.
- Added/updated dependencies in `pyproject.toml` for rendering pipeline.
- Refactored `src/make_movie.py` scene creation interface to return only scene and camera node, removing unused mesh node return.

### Fixed
- Compatibility handling for `trimesh` API differences around degenerate face removal.
- Compatibility handling for `pyrender.PerspectiveCamera` `aspect_ratio` argument differences.
