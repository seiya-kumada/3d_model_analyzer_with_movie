# STL 3D回転動画生成ツール 設計書

## 1. 目的
STLファイルを読み込み、ヘッドレス環境(Linux, CLI)で3D表示し、視点を1周回転させた動作をMP4に保存する。

実装入口は `src/make_movie.py`。

## 2. 選定技術
- 言語: Python 3.x（`uv`で固定）
- STL読み込み/前処理: `trimesh`
- 3Dレンダリング: `pyrender`（`OffscreenRenderer`）
- 動画書き出し: `imageio[ffmpeg]`（`mp4` / `h264`）
- CLI: `argparse`

## 3. ファイル構成
- `src/make_movie.py`
  - CLI入口兼実処理
  - 関数分割で `make_movie` をオーケストレーションとしてまとめる構成
- `src` 配下のみを更新対象

## 4. CLI仕様
### 実行例
```bash
uv run python src/make_movie.py \
  --input_path /path/to/model.stl \
  --duration 12 \
  --fps 30 \
  --resolution 1280x720 \
  --output_dir_path /path/to/out
```

### オプション
- `--input_path`（必須）
  - STLファイルのパス（1ファイル）
- `--duration`（任意）
  - 動画秒数、既定 `10` 秒
  - `10 <= duration <= 20`
- `--fps`（任意）
  - 既定 `30`
  - 1以上の整数
- `--resolution`（任意）
  - 書式 `WIDTHxHEIGHT`
  - 既定 `1280x720`
- `--output_dir_path`（必須）
  - MP4保存先ディレクトリ（存在しなければ作成）

## 5. 出力仕様
- 保存先: `<output_dir_path>/<入力ファイル名>.mp4`
- 上書き: 許可
- コーデック: `libx264`
- 背景色: 白、モデルはデフォルトシェーディング

## 6. 処理フロー
1. 引数をパース
2. `--input_path` と `--output_dir_path` を検証
3. STL読み込み
   - `trimesh.load(..., force="mesh", process=True)`
   - 法線補正を含む前処理
4. 単一メッシュ化
5. モデルの正規化（中心へ移動、スケール調整）
6. `duration * fps` で総フレーム数を決定
7. カメラ姿勢列を生成
   - 総フレームを3分割し、順に Y 軸、X 軸、Z 軸を1周回転
8. 各フレームで
   - `pyrender` オフスクリーンレンダリング
   - `imageio` でフレームを `mp4` に追記
9. 書き出し確定

## 7. エラーハンドリング方針
- 入力ファイル未存在、読込失敗、解決不能なメッシュ状態、ffmpeg不足、レンダラー生成失敗、動画書き出し失敗は即時失敗（非ゼロ終了）
- 軽微な崩れは前処理で救済を試行、補正不能時は例外で終了

## 8. 非機能要件
- 実行環境: Linux、GUI不要
- 処理対象: STL単体ファイル
- `pyrender` ヘッドレス実行は OpenGL/OpenGLES 系依存あり（必要に応じて `egl`/`osmesa` 準備）

## 9. 将来拡張
- ズームや複数軸軌道、進捗表示、`--quiet` などの UX 拡張

## 10. 実装進捗（反映内容）
- Python 固定: `3.12.3` (`pyproject.toml` / `uv python pin`)
- 依存追加: `numpy`, `trimesh`, `pyrender`, `imageio`, `imageio-ffmpeg`
- ライブラリAPI差分対策:
  - `trimesh.remove_degenerate_faces` 非存在時の代替処理
  - `pyrender.PerspectiveCamera` の `aspect_ratio` 非対応対策（`yfov` のみ使用）
- 視点回転: Y→X→Z 1周ずつを順次実行
- リファクタ:
  - フレーム生成と描画の分離（`_camera_pose_sequence`, `_render_sequence`）
  - `_create_scene` の戻り値を `mesh_node` 除去して簡潔化

## 11. トラブルシューティング
- `Trimesh` の `remove_degenerate_faces` 属性エラー
  - 原因: ライブラリ差分
  - 対応: `hasattr` 判定と代替面積ベース除去

- `PerspectiveCamera` の `aspect_ratio` 引数エラー
  - 原因: `pyrender` 版差分
  - 対応: `yfov` だけで初期化
