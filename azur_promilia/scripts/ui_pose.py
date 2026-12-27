"""Bake the game's character-detail (UI Detail) pose onto the exported meshes.

The in-game character page renders a real-time Timeline: the character plays the
``anim_<id>@UIDetail.anim`` clip (compressed muscle clip, generic bindings) in a
3D UI scene. This module samples that clip at the start of its idle loop and
deforms the SkinnedMeshRenderer geometry with the exact bind poses, so the
handbook can show the same pose without running Unity.

Only reads game bundles, never modifies them.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import Any

import numpy as np

from extract_assets import split_parts


def _quat_matrix(q: np.ndarray) -> np.ndarray:
    x, y, z, w = [float(v) for v in q]
    n = x * x + y * y + z * z + w * w
    if n < 1e-12:
        return np.eye(3)
    s = 2.0 / n
    xx, yy, zz = x * x * s, y * y * s, z * z * s
    xy, xz, yz = x * y * s, x * z * s, y * z * s
    wx, wy, wz = w * x * s, w * y * s, w * z * s
    return np.array(
        [
            [1.0 - (yy + zz), xy - wz, xz + wy],
            [xy + wz, 1.0 - (xx + zz), yz - wx],
            [xz - wy, yz + wx, 1.0 - (xx + yy)],
        ],
        dtype=np.float64,
    )


def _euler_matrix(euler: np.ndarray) -> np.ndarray:
    rx, ry, rz = np.deg2rad(np.asarray(euler, dtype=np.float64))
    cx, sx = np.cos(rx), np.sin(rx)
    cy, sy = np.cos(ry), np.sin(ry)
    cz, sz = np.cos(rz), np.sin(rz)
    rx_m = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    ry_m = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rz_m = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return ry_m @ rx_m @ rz_m


def _trs_matrix(position: np.ndarray, rotation: np.ndarray, scale: np.ndarray, euler: np.ndarray | None = None) -> np.ndarray:
    matrix = np.eye(4, dtype=np.float64)
    rot = _euler_matrix(euler) if euler is not None else _quat_matrix(rotation)
    matrix[:3, :3] = rot * np.asarray(scale, dtype=np.float64)[None, :]
    matrix[:3, 3] = np.asarray(position, dtype=np.float64)
    return matrix


def _curve_span(binding: dict[str, Any]) -> int:
    if binding.get("typeID") == 4:
        return 4 if binding.get("attribute") == 2 else 3
    return 1


class UIPose:
    """Decoded UIDetail clip + per-part skeleton solver."""

    def __init__(
        self,
        clip_tree: dict[str, Any],
        clip_path: str,
    ) -> None:
        self.clip_path = clip_path
        self.tree = clip_tree
        self.name = clip_tree.get("m_Name", "")
        self.stop_time = float(clip_tree["m_MuscleClip"]["m_StopTime"])
        clip = clip_tree["m_MuscleClip"]["m_Clip"]["data"]
        self.stream_n = int(clip["m_StreamedClip"]["curveCount"])
        self.dense = clip["m_DenseClip"]
        self.constant_data = clip["m_ConstantClip"]["data"]
        self.bindings = clip_tree["m_ClipBindingConstant"]["genericBindings"]
        self.curve_starts: list[int] = []
        total = 0
        for binding in self.bindings:
            self.curve_starts.append(total)
            total += _curve_span(binding)
        self.total_curves = total
        self.stream_frames = self._parse_streamed(clip["m_StreamedClip"]["data"])
        self._part_cache: dict[str, tuple[dict[int, np.ndarray], dict[int, str]]] = {}
        self._hash_to_path: dict[int, str] = {}

    # -- clip decoding -------------------------------------------------
    def _parse_streamed(self, raw: list[int]) -> list[tuple[float, dict[int, tuple[float, float, float, float]]]]:
        buffer = struct.pack("<%dI" % len(raw), *raw)
        frames: list[tuple[float, dict[int, tuple[float, float, float, float]]]] = []
        offset = 0
        while offset < len(buffer):
            time, count = struct.unpack_from("<fi", buffer, offset)
            offset += 8
            keys: dict[int, tuple[float, float, float, float]] = {}
            for _ in range(count):
                index, c0, c1, c2, c3 = struct.unpack_from("<i4f", buffer, offset)
                offset += 20
                keys[index] = (c0, c1, c2, c3)
            if np.isfinite(time):
                frames.append((float(time), keys))
        frames.sort(key=lambda item: item[0])
        return frames

    def _stream_value(self, curve_index: int, target_time: float) -> float:
        # Collect the keyframes of one streamed curve. Frames are sparse: a frame
        # only stores curves whose key exists at that time.
        samples = [
            (time, keys[curve_index][3])
            for time, keys in self.stream_frames
            if curve_index in keys
        ]
        if not samples:
            return 0.0
        if target_time <= samples[0][0]:
            return samples[0][1]
        if target_time >= samples[-1][0]:
            return samples[-1][1]
        for (t0, v0), (t1, v1) in zip(samples, samples[1:]):
            if t0 <= target_time <= t1:
                if t1 - t0 < 1e-9:
                    return v1
                alpha = (target_time - t0) / (t1 - t0)
                return v0 + (v1 - v0) * alpha
        return samples[-1][1]

    def sample(self, target_time: float) -> list[float]:
        values = [0.0] * self.total_curves
        for curve_index in range(self.stream_n):
            values[curve_index] = self._stream_value(curve_index, target_time)

        frame_f = (target_time - float(self.dense["m_BeginTime"])) * float(self.dense["m_SampleRate"])
        frame_count = int(self.dense["m_FrameCount"])
        curve_count = int(self.dense["m_CurveCount"])
        frame_f = min(max(frame_f, 0.0), max(frame_count - 1, 0))
        f0 = int(np.floor(frame_f))
        f1 = min(f0 + 1, frame_count - 1)
        alpha = frame_f - f0
        sample_array = self.dense["m_SampleArray"]
        base0 = f0 * curve_count
        base1 = f1 * curve_count
        for i in range(curve_count):
            v0 = float(sample_array[base0 + i])
            v1 = float(sample_array[base1 + i])
            values[self.stream_n + i] = v0 + (v1 - v0) * alpha

        const_base = self.stream_n + curve_count
        constant = self.constant_data
        cursor = 0
        for binding, start in zip(self.bindings, self.curve_starts):
            span = _curve_span(binding)
            if start >= const_base:
                values[start:start + span] = [float(v) for v in constant[cursor:cursor + span]]
                cursor += span
        return values

    # -- skeleton / skinning -------------------------------------------
    def _index_part(self, asset_file: Any) -> tuple[dict[int, np.ndarray], dict[int, str]]:
        key = getattr(asset_file, "name", str(id(asset_file)))
        cached = self._part_cache.get(key)
        if cached is not None:
            return cached
        parents: dict[int, int | None] = {}
        names: dict[int, str] = {}
        local: dict[int, tuple[tuple[float, float, float], tuple[float, float, float, float], tuple[float, float, float]]] = {}
        for object_id, obj in asset_file.objects.items():
            if obj.type.name != "Transform":
                continue
            transform = obj.read()
            game_object = transform.m_GameObject.deref().read()
            names[object_id] = game_object.m_Name
            parents[object_id] = transform.m_Father.path_id if transform.m_Father else None
            p = transform.m_LocalPosition
            q = transform.m_LocalRotation
            s = transform.m_LocalScale
            local[object_id] = ((p.x, p.y, p.z), (q.x, q.y, q.z, q.w), (s.x, s.y, s.z))
        paths: dict[int, str] = {}

        def path_of(object_id: int) -> str:
            if object_id in paths:
                return paths[object_id]
            parts: list[str] = []
            current: int | None = object_id
            while current in names:
                parts.append(names[current])
                current = parents.get(current)
            path = "/".join(reversed(parts))
            paths[object_id] = path
            return path

        for object_id in names:
            full_path = path_of(object_id)
            segments = full_path.split("/")
            # Drop the FBX file root name; the clip binds paths from "Global/...".
            relative = "/".join(segments[1:]) if len(segments) > 1 else full_path
            self._hash_to_path[zlib.crc32(relative.encode("utf-8")) & 0xFFFFFFFF] = relative
        self._part_cache[key] = (local, parents, names, paths)
        return self._part_cache[key]

    def _animation_channels(self, values: list[float]) -> dict[str, dict[int, np.ndarray]]:
        channels: dict[str, dict[int, np.ndarray]] = {}
        for binding, start in zip(self.bindings, self.curve_starts):
            if binding.get("typeID") != 4:
                continue
            path = self._hash_to_path.get(binding["path"])
            if not path:
                continue
            span = _curve_span(binding)
            channels.setdefault(path, {})[binding["attribute"]] = np.asarray(values[start:start + span], dtype=np.float64)
        return channels

    def _world_matrices(self, asset_file: Any, channels: dict[str, dict[int, np.ndarray]]) -> tuple[dict[int, np.ndarray], dict[int, str]]:
        # _index_part returns 4 items; keep compatibility with the cached tuple.
        local, parents, names, paths = self._part_cache[getattr(asset_file, "name", str(id(asset_file)))]
        world: dict[int, np.ndarray] = {}

        def world_of(object_id: int) -> np.ndarray:
            if object_id in world:
                return world[object_id]
            full_path = paths.get(object_id, "")
            segments = full_path.split("/")
            relative = "/".join(segments[1:]) if len(segments) > 1 else full_path
            position, rotation, scale = local.get(object_id, ((0, 0, 0), (0, 0, 0, 1), (1, 1, 1)))
            position = np.asarray(position, dtype=np.float64)
            rotation = np.asarray(rotation, dtype=np.float64)
            scale = np.asarray(scale, dtype=np.float64)
            anim = channels.get(relative)
            euler = None
            if anim:
                if 1 in anim:
                    position = anim[1]
                if 2 in anim:
                    rotation = anim[2]
                if 3 in anim:
                    scale = anim[3]
                if 4 in anim:
                    euler = anim[4]
            matrix = _trs_matrix(position, rotation, scale, euler)
            parent = parents.get(object_id)
            if parent in names:
                matrix = world_of(parent) @ matrix
            world[object_id] = matrix
            return matrix

        for object_id in names:
            world_of(object_id)
        return world, names

    def skin(
        self,
        asset_file: Any,
        renderer: Any,
        mesh: Any,
        handler: Any,
        positions: np.ndarray,
        normals: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Deform bind-pose vertices/normals (Unity coordinates) by the sampled clip."""
        self._index_part(asset_file)
        if not hasattr(self, "_values"):
            raise RuntimeError("sample() must be called first")
        values = self._values
        channels = self._animation_channels(values)
        world, _ = self._world_matrices(asset_file, channels)
        bone_ptrs = list(getattr(renderer, "m_Bones", []) or [])
        bind_poses = list(getattr(mesh, "m_BindPose", []) or [])
        if not bone_ptrs or not bind_poses:
            return positions, normals
        skin_matrices = np.stack(
            [
                world[bone.path_id] @ np.array(
                    [[getattr(bp, f"e{i}{j}") for j in range(4)] for i in range(4)],
                    dtype=np.float64,
                )
                for bone, bp in zip(bone_ptrs, bind_poses)
            ]
        )
        bone_indices = getattr(handler, "m_BoneIndices", None)
        bone_weights = getattr(handler, "m_BoneWeights", None)
        if not bone_indices or not bone_weights:
            # Rigid meshes without skin weights (eyes / eyebrows): follow the first bone.
            matrix = skin_matrices[0]
            out_positions = positions @ matrix[:3, :3].T + matrix[:3, 3]
            out_normals = normals @ matrix[:3, :3].T
            lengths = np.linalg.norm(out_normals, axis=1, keepdims=True)
            out_normals = np.divide(out_normals, lengths, out=np.zeros_like(out_normals), where=lengths > 1e-8)
            return out_positions, out_normals

        indices = np.asarray(bone_indices, dtype=np.int64)
        weights = np.asarray(bone_weights, dtype=np.float64)
        homogeneous = np.concatenate([positions, np.ones((len(positions), 1), dtype=np.float64)], axis=1)
        out_positions = np.zeros_like(positions, dtype=np.float64)
        out_normals = np.zeros_like(normals, dtype=np.float64)
        max_bone = len(skin_matrices) - 1
        for slot in range(indices.shape[1]):
            slot_indices = np.clip(indices[:, slot], 0, max_bone)
            slot_weights = weights[:, slot:slot + 1]
            matrices = skin_matrices[slot_indices]
            out_positions += slot_weights * np.einsum("nij,nj->ni", matrices, homogeneous)[:, :3]
            out_normals += slot_weights * np.einsum("nij,nj->ni", matrices[:, :3, :3], normals)
        lengths = np.linalg.norm(out_normals, axis=1, keepdims=True)
        out_normals = np.divide(out_normals, lengths, out=out_normals, where=lengths > 1e-8)
        return out_positions, out_normals

    def prepare(self, target_time: float = 0.0) -> None:
        self._values = self.sample(target_time)


def _find_clip_container(by_path: dict[str, list[dict[str, Any]]], anim_id: str) -> str:
    wanted = f"/cinematic/{anim_id.lower()}/base/anim_{anim_id.lower()}@uidetail.anim"
    for lower_path, records in by_path.items():
        if not lower_path.endswith(wanted):
            continue
        for record in records:
            for container in record.get("container", []):
                if container.lower() == lower_path:
                    return container
    raise FileNotFoundError(f"UIDetail animation clip not found: anim_{anim_id}@UIDetail.anim")


def load_ui_pose(
    game: Path,
    by_path: dict[str, list[dict[str, Any]]],
    cache: dict[tuple[str, str], Any],
    unit: str,
    *,
    target_time: float = 0.0,
) -> UIPose:
    """Load ``anim_<unit suffix>@UIDetail.anim`` and sample it at target_time."""
    from extract_handbook_models import bundle_environment, find_asset_record

    anim_id = unit.split("_", 2)[2]
    clip_path = _find_clip_container(by_path, anim_id)
    record = find_asset_record(by_path, clip_path)
    if not record:
        raise FileNotFoundError(clip_path)
    env = bundle_environment(game, record, cache)
    ptr = env.container.container_dict.get(clip_path)
    if not ptr:
        raise FileNotFoundError(clip_path)
    obj = ptr.deref()
    tree = obj.read_typetree()
    pose = UIPose(tree, clip_path)
    pose.prepare(target_time)
    return pose
