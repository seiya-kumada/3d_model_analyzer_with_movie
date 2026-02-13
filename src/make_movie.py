"""Render an STL model and save a rotating view as an MP4 movie.

Usage:
    uv run python src/make_movie.py \
      --input_path /path/to/model.stl \
      --duration 12 \
      --fps 30 \
      --resolution 1280x720 \
      --output_dir_path /path/to/out
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import trimesh
import pyrender
import imageio.v2 as imageio


@dataclass(frozen=True)
class Resolution:
    """解像度（幅x高さ）を保持する不変データクラス。"""
    width: int
    height: int


def _parse_args() -> argparse.Namespace:
    """コマンドライン引数を解析して検証する。

    対応オプション:
    - input_path: 入力STLファイルパス（必須）
    - duration: 動画の秒数（既定10、10〜20）
    - fps: フレームレート（既定30）
    - resolution: 解像度（例: 1280x720）
    - output_dir_path: 出力ディレクトリ（必須）
    """
    parser = argparse.ArgumentParser(
        description="Render one STL file into a rotating MP4 movie."
    )
    parser.add_argument(
        "--input_path",
        required=True,
        help="Path to input STL file.",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=10,
        help="Output duration in seconds. Must be 10-20 seconds.",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=30,
        help="Frames per second. Must be >= 1.",
    )
    parser.add_argument(
        "--resolution",
        type=_parse_resolution,
        default=Resolution(width=1280, height=720),
        help="Output resolution as WIDTHxHEIGHT. Default: 1280x720.",
    )
    parser.add_argument(
        "--output_dir_path",
        required=True,
        help="Directory where output mp4 will be saved.",
    )

    args = parser.parse_args()
    _validate_args(args)
    return args


def _parse_resolution(value: str) -> Resolution:
    """解像度文字列を `WIDTHxHEIGHT` 形式で検証して解析する。

    例: `1280x720`

    戻り値:
        Resolution: 幅と高さを持つデータクラス

    例外:
        argparse.ArgumentTypeError: 形式不正または非正の値を指定した場合
    """
    match = re.fullmatch(r"(\d+)x(\d+)", value.strip().lower())
    if not match:
        raise argparse.ArgumentTypeError("--resolution must be WIDTHxHEIGHT like 1280x720")

    width, height = map(int, match.groups())
    if width <= 0 or height <= 0:
        raise argparse.ArgumentTypeError("width and height must be positive integers")

    return Resolution(width=width, height=height)


def _validate_args(args: argparse.Namespace) -> None:
    """コマンドライン引数の整合性を検証する。

    チェック内容:
    - input_path が存在するファイルであること
    - duration が10〜20の範囲であること
    - fps が1以上であること
    - output_dir_path が存在しない場合は作成し、ディレクトリであること

    不正な場合は argparse.ArgumentTypeError を送出する。
    """
    input_path = Path(args.input_path)
    if not input_path.exists() or not input_path.is_file():
        raise argparse.ArgumentTypeError(f"input_path not found: {input_path}")

    if not 10 <= args.duration <= 20:
        raise argparse.ArgumentTypeError("duration must be between 10 and 20 seconds")

    if args.fps < 1:
        raise argparse.ArgumentTypeError("fps must be at least 1")

    output_dir = Path(args.output_dir_path)
    if not output_dir.exists():
        output_dir.mkdir(parents=True, exist_ok=True)
    if not output_dir.is_dir():
        raise argparse.ArgumentTypeError(f"output_dir_path is not a directory: {output_dir}")


def _load_stl_mesh(input_path: Path) -> trimesh.Trimesh:
    """STLファイルを読み込み、レンダリング可能な三角メッシュに整形する。

    処理内容:
    - trimeshでSTLを読み込む（Sceneの場合はジオメトリを結合）
    - 三角メッシュであることを検証
    - 面データが存在することを検証
    - 最低限の前処理（退化面除去、未参照頂点除去、原点合わせ、法線補正）

    戻り値:
        trimesh.Trimesh: 描画に使用する単一メッシュ

    例外:
        RuntimeError: メッシュ読込不可、面なし、または補正不能な状態
    """
    mesh = trimesh.load(input_path, force="mesh", process=True)

    # 読み込み対象の構成によりSceneが返る場合があるため、ジオメトリを1つのメッシュにまとめる。
    if isinstance(mesh, trimesh.Scene):
        if not mesh.geometry:
            raise RuntimeError("Loaded STL scene has no geometry")
        meshes = [g for g in mesh.geometry.values() if isinstance(g, trimesh.Trimesh)]
        if not meshes:
            raise RuntimeError("Loaded STL scene does not contain mesh geometry")
        mesh = trimesh.util.concatenate(meshes)

    if not isinstance(mesh, trimesh.Trimesh):
        raise RuntimeError("Failed to load a valid triangular mesh from the STL file")

    if len(mesh.faces) == 0:
        raise RuntimeError("Mesh contains no faces")

    # 描画が安定するよう最小限の正規化を行う。
    _remove_degenerate_faces(mesh)
    mesh.remove_unreferenced_vertices()
    mesh.rezero()
    mesh.fix_normals()
    if not mesh.is_winding_consistent:
        mesh.fix_normals()

    return mesh


def _remove_degenerate_faces(mesh: trimesh.Trimesh) -> None:
    """環境によって実装が違う場合があるため、退化面除去を2パターンで行う。

    退化面（面積ゼロの三角形）を除去するための処理を行う。

    - `remove_degenerate_faces` があればそれを使う
    - 無ければ、面積がほぼ0の三角形を自前で除外する
    """
    if hasattr(mesh, "remove_degenerate_faces"):
        mesh.remove_degenerate_faces()
        return

    if len(mesh.faces) == 0:
        return

    triangles = mesh.vertices[mesh.faces]
    areas = trimesh.triangles.area(triangles)
    keep = areas > np.finfo(float).eps
    if not keep.any():
        raise RuntimeError("All faces were degenerate")

    if keep.all():
        return

    mesh.update_faces(keep)


def _prepare_mesh(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """メッシュを表示向けに前処理する。

    処理内容:
    - メッシュの現在のバウンディングボックスサイズから最大辺長を算出
    - 目安として最大辺長を1.2に収まるよう縮小
    - 重心を原点に移動して中心寄せ
    - 処理済みメッシュを返却
    """
    bounds = mesh.bounds
    extents = bounds[1] - bounds[0]
    max_extent = float(extents.max())

    if not np.isfinite(max_extent) or max_extent <= 0:
        raise RuntimeError("Invalid mesh extents")

    # おおよそビュー内に収まるようにモデルを拡縮し、中心が画面中央に来るよう整える。
    scale = 1.2 / max_extent
    mesh.apply_scale(scale)
    mesh.apply_translation(-mesh.centroid)

    return mesh


def _create_scene(mesh: trimesh.Trimesh) -> tuple[pyrender.Scene, pyrender.Node]:
    """描画用のシーンを生成する。

    処理内容:
    - TrimeshをPyrenderで描画できるメッシュに変換して追加
    - 背景色を白、環境光を設定
    - +Z方向から原点を見る初期カメラ姿勢でカメラノードを作成
    - 方向光とポイントライトを追加して陰影を付ける
    - 生成したシーンとカメラノードを返す
    """
    render_mesh = pyrender.Mesh.from_trimesh(mesh, smooth=True)

    scene = pyrender.Scene(
        bg_color=[1.0, 1.0, 1.0, 1.0],
        ambient_light=[0.25, 0.25, 0.25],
    )
    scene.add(render_mesh)

    # Camera looking toward origin from +Z.
    camera = pyrender.PerspectiveCamera(yfov=np.pi / 3.0)
    camera_base_pose = np.array(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 2.5],
            [0.0, 0.0, 0.0, 1.0],
        ]
    )
    camera_node = scene.add(camera, pose=camera_base_pose)

    # Keep the background bright with a directional light and one point light.
    sunlight = pyrender.DirectionalLight(color=np.ones(3), intensity=2.0)
    sunlight_pose = np.array(
        [
            [1.0, 0.0, 0.0, 2.0],
            [0.0, 1.0, 0.0, 2.0],
            [0.0, 0.0, 1.0, 2.0],
            [0.0, 0.0, 0.0, 1.0],
        ]
    )
    scene.add(sunlight, pose=sunlight_pose)
    point_light = pyrender.PointLight(color=np.ones(3), intensity=8.0)
    point_light_pose = np.array(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 1.5],
            [0.0, 0.0, 1.0, 2.5],
            [0.0, 0.0, 0.0, 1.0],
        ]
    )
    scene.add(point_light, pose=point_light_pose)

    return scene, camera_node


def _rotation_about_y(angle_rad: float) -> np.ndarray:
    """Y軸回転行列（4x4同次変換）を生成する。

    引数の角度分だけ、原点まわりのY軸で回転する行列を返す。
    """
    c = np.cos(angle_rad)
    s = np.sin(angle_rad)
    return np.array(
        [
            [c, 0.0, s, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [-s, 0.0, c, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ]
    )


def _rotation_about_x(angle_rad: float) -> np.ndarray:
    """X軸回転行列（4x4同次変換）を生成する。

    引数の角度分だけ、原点まわりのX軸で回転する行列を返す。
    """
    c = np.cos(angle_rad)
    s = np.sin(angle_rad)
    return np.array(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, c, -s, 0.0],
            [0.0, s, c, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ]
    )


def _rotation_about_z(angle_rad: float) -> np.ndarray:
    """Z軸回転行列（4x4同次変換）を生成する。

    引数の角度分だけ、原点まわりのZ軸で回転する行列を返す。
    """
    c = np.cos(angle_rad)
    s = np.sin(angle_rad)
    return np.array(
        [
            [c, -s, 0.0, 0.0],
            [s, c, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ]
    )


def _camera_pose(angle_rad: float, base_pose: np.ndarray, axis: str) -> np.ndarray:
    """指定軸でカメラ姿勢を回転させた行列を返す。

    - axis が "x" のときはX軸回転
    - axis が "z" のときはZ軸回転
    - それ以外はY軸回転
    """
    if axis == "x":
        rotation = _rotation_about_x(angle_rad)
    elif axis == "z":
        rotation = _rotation_about_z(angle_rad)
    else:
        rotation = _rotation_about_y(angle_rad)

    return rotation @ base_pose


def _camera_pose_sequence(
    base_pose: np.ndarray, frames: int
) -> list[np.ndarray]:
    """カメラ姿勢の時系列を生成する。

    全体フレーム数を次の3区間に分割して生成する:
    - Y軸周り回転の1/3
    - X軸周り回転の1/3
    - Z軸周り回転の残り
    各区間で 0→2π を均等に回転し、回転行列を積んだ姿勢列を返す。
    """
    segments = [
        ("y", frames // 3),
        ("x", frames // 3),
        ("z", frames - 2 * (frames // 3)),
    ]

    poses: list[np.ndarray] = []
    for axis, axis_frames in segments:
        if axis_frames <= 0:
            continue
        for i in range(axis_frames):
            angle = (2.0 * np.pi * i) / axis_frames
            poses.append(_camera_pose(angle, base_pose, axis))
    return poses


def _render_sequence(
    scene: pyrender.Scene,
    camera_node: int,
    renderer: pyrender.OffscreenRenderer,
    writer: imageio.core.util.ArrayLike,
    poses: list[np.ndarray],
) -> None:
    """カメラ姿勢列に沿ってオフスクリーン描画し、各フレームを保存する。

    各poseごとにカメラノードの姿勢を更新し、シーンをレンダリングして
    RGB3チャネルを動画ライタに追記する。
    """
    for pose in poses:
        scene.set_pose(camera_node, pose=pose)
        color, _ = renderer.render(scene)
        writer.append_data(color[:, :, :3])


def _build_output_path(input_path: Path, output_dir: Path) -> Path:
    """出力先のmp4パスを作成する。

    入力STLの拡張子を除いたファイル名（stem）を使い、
    指定した出力ディレクトリ配下に `.mp4` を付けて返す。
    """
    return output_dir / f"{input_path.stem}.mp4"


def make_movie(args: argparse.Namespace) -> Path:
    """コマンドライン引数に基づき、STL動画生成処理を一括実行する。

    1) STL読込
    2) メッシュ前処理
    3) シーン/カメラを構築
    4) カメラ軌跡を作成
    5) フレームをレンダリングしてmp4として保存
    6) 生成した出力パスを返却
    """
    input_path = Path(args.input_path)
    output_dir = Path(args.output_dir_path)
    resolution = args.resolution
    fps = args.fps
    duration = args.duration

    mesh = _load_stl_mesh(input_path)
    mesh = _prepare_mesh(mesh)

    scene, camera_node = _create_scene(mesh)
    camera_node_pose = scene.get_pose(camera_node)
    frames = int(round(duration * fps))

    renderer = pyrender.OffscreenRenderer(
        viewport_width=resolution.width,
        viewport_height=resolution.height,
    )

    output_path = _build_output_path(input_path, output_dir)
    writer = imageio.get_writer(
        output_path,
        mode="I",
        fps=fps,
        codec="libx264",
        quality=8,
        output_params=["-pix_fmt", "yuv420p"],
    )

    camera_poses = _camera_pose_sequence(camera_node_pose, frames)

    try:
        _render_sequence(scene, camera_node, renderer, writer, camera_poses)
    finally:
        renderer.delete()
        writer.close()

    return output_path


def main() -> None:
    try:
        args = _parse_args()
        output = make_movie(args)
    except (argparse.ArgumentTypeError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1)
    except Exception as exc:  # pragma: no cover
        print(f"Unexpected error: {exc}", file=sys.stderr)
        raise SystemExit(1)

    print(f"Saved movie: {output}")


if __name__ == "__main__":
    main()
