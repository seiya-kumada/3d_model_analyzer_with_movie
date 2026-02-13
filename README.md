# STL 3D回転動画生成ツール

Python + uv で、STLを読み込んで視点を回転させたMP4動画を作るCLIツールです。

## 必要条件
- Linux
- uv
- Python `3.12.3`

## セットアップ
```bash
uv sync
```

## 実行
```bash
uv run python src/make_movie.py \
  --input_path /path/to/model.stl \
  --duration 10 \
  --fps 30 \
  --resolution 1280x720 \
  --output_dir_path /path/to/output
```

## 出力
`<output_dir_path>/<入力ファイル名>.mp4`

## 詳細
- 設計・仕様: [DESIGN.md](./DESIGN.md)
- 変更履歴: [CHANGELOG.md](./CHANGELOG.md)
- 運用ルール: [AGENTS.md](./AGENTS.md)
