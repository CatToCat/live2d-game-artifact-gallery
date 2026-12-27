"""Bake raw handbook GLB models into standard VRM MToon (``VRMC_materials_mtoon``).

The raw exporter writes plain PBR materials with Unity material parameters in
``material.extras``.  The viewer intentionally does not ship a bespoke shader:
instead this script bakes the game-specific look (hair mask texture, stocking
dye, ILM ambient occlusion) into ordinary albedo textures and writes standard
MToon material extensions that any glTF viewer with
``@pixiv/three-vrm-materials-mtoon`` (or a VRM viewer) can render.

The function :func:`convert_glb_file` is idempotent: already-converted files
(``extensionsUsed`` contains ``VRMC_materials_mtoon``) are left untouched, so
the same step can be called from the extractor after every export.
"""

from __future__ import annotations

import argparse
import copy
import io
import json
import struct
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

MTOON_EXTENSION = "VRMC_materials_mtoon"

# Game shader kind -> MToon mapping.  Colours in extras are Unity linear colour
# values, which matches glTF linear factors, so they can be copied as-is.
STYLE: dict[str, dict[str, Any]] = {
    "cloth": {
        "shade": (0.66, 0.69, 0.82),
        "shift": 0.02,
        "toony": 0.86,
        "rim_scale": 0.10,
        "rim_power": 2.4,
        "outline_width": 0.0018,
        "outline_tint": (0.10, 0.11, 0.16),
    },
    "hair": {
        "shade": (0.58, 0.61, 0.76),
        "shift": 0.03,
        "toony": 0.88,
        "rim_scale": 0.12,
        "rim_power": 2.4,
        "outline_width": 0.0020,
        "outline_tint": None,  # derived from _ColorMinR
        "matcap_factor": (1.8, 1.8, 2.0),
    },
    "face": {
        "shade": (0.86, 0.79, 0.81),
        "shift": 0.35,
        "toony": 0.55,
        "rim_scale": 0.0,
        "rim_power": 2.4,
        "outline_width": 0.0012,
        "outline_tint": (0.34, 0.25, 0.27),
    },
    "fur": {
        "shade": (0.68, 0.70, 0.82),
        "shift": 0.02,
        "toony": 0.86,
        "rim_scale": 0.08,
        "rim_power": 2.4,
        "outline_width": 0.0018,
        "outline_tint": (0.10, 0.11, 0.16),
    },
    # Flat (unlit-looking) materials: shade colour equals diffuse colour so the
    # MToon terminator does not darken eyes / eyebrows.
    "eyes": {
        "shade": (1.0, 1.0, 1.0),
        "shift": 0.0,
        "toony": 0.9,
        "rim_scale": 0.0,
        "rim_power": 5.0,
        "outline_width": 0.0,
        "outline_tint": None,
    },
    "eyebrow": {
        "shade": (1.0, 1.0, 1.0),
        "shift": 0.0,
        "toony": 0.9,
        "rim_scale": 0.0,
        "rim_power": 5.0,
        "outline_width": 0.0,
        "outline_tint": None,
    },
    "simplelit": {
        "shade": (1.0, 1.0, 1.0),
        "shift": 0.0,
        "toony": 0.9,
        "rim_scale": 0.0,
        "rim_power": 5.0,
        "outline_width": 0.0,
        "outline_tint": None,
    },
}

BAKE_KINDS = {"cloth", "fur", "hair"}


def srgb_to_linear(value: np.ndarray) -> np.ndarray:
    return np.where(value <= 0.04045, value / 12.92, ((value + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(value: np.ndarray) -> np.ndarray:
    value = np.clip(value, 0.0, 1.0)
    return np.where(value <= 0.0031308, value * 12.92, 1.055 * np.power(value, 1.0 / 2.4) - 0.055)


def rgb(colors: dict[str, Any], key: str, fallback: tuple[float, float, float]) -> np.ndarray:
    value = colors.get(key)
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        return np.array(fallback, dtype=np.float32)
    return np.array([float(value[0]), float(value[1]), float(value[2])], dtype=np.float32)


def smoothstep(edge0: float, edge1: float, value: np.ndarray) -> np.ndarray:
    t = np.clip((value - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def encode_png(array: np.ndarray, mode: str) -> bytes:
    image = Image.fromarray(np.clip(array, 0.0, 1.0).__mul__(255.0).round().astype(np.uint8), mode)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False)
    return buffer.getvalue()


def decode_rgba(data: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(data)) as image:
        return np.asarray(image.convert("RGBA"), dtype=np.float32) / 255.0


def decode_rgb(data: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(data)) as image:
        return np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0


class GlbDocument:
    def __init__(self, data: bytes) -> None:
        magic, version, total = struct.unpack_from("<4sII", data, 0)
        if magic != b"glTF" or version != 2:
            raise ValueError("not a GLB 2 file")
        offset = 12
        json_chunk = None
        bin_chunk = b""
        while offset < min(total, len(data)):
            length, kind = struct.unpack_from("<I4s", data, offset)
            payload = data[offset + 8 : offset + 8 + length]
            if kind == b"JSON":
                json_chunk = payload
            elif kind == b"BIN\x00":
                bin_chunk = payload
            offset += 8 + length
        if json_chunk is None:
            raise ValueError("missing JSON chunk")
        self.json: dict[str, Any] = json.loads(json_chunk.rstrip(b"\x00 ").decode("utf-8"))
        self.binary = bin_chunk

    def view_bytes(self, view_index: int) -> bytes:
        view = self.json["bufferViews"][view_index]
        start = view.get("byteOffset", 0)
        return self.binary[start : start + view["byteLength"]]

    def image_bytes(self, image_index: int) -> bytes:
        return self.view_bytes(self.json["images"][image_index]["bufferView"])

    def texture_image(self, texture_index: int) -> int:
        return int(self.json["textures"][texture_index]["source"])


class Repacker:
    """Rebuilds the binary chunk, keeping only referenced buffer views."""

    def __init__(self, doc: GlbDocument) -> None:
        self.doc = doc
        self.binary = bytearray()
        self.views: list[dict[str, Any]] = []
        self.images: list[dict[str, Any]] = []
        self.textures: list[dict[str, Any]] = []
        self._view_map: dict[int, int] = {}
        self._image_bytes: dict[int, bytes] = {}
        self._texture_map: dict[tuple[int, int | None], int] = {}

    def _append_view(self, data: bytes, extra: dict[str, Any] | None = None) -> int:
        while len(self.binary) % 4:
            self.binary.append(0)
        view: dict[str, Any] = {"buffer": 0, "byteOffset": len(self.binary), "byteLength": len(data)}
        if extra:
            view.update(extra)
        self.binary.extend(data)
        self.views.append(view)
        return len(self.views) - 1

    def remap_accessor_views(self) -> None:
        old_views = self.doc.json["bufferViews"]
        for accessor in self.doc.json.get("accessors", []):
            old_index = accessor.get("bufferView")
            if old_index is None:
                continue
            if old_index not in self._view_map:
                copied = {k: v for k, v in old_views[old_index].items() if k not in ("buffer", "byteOffset", "byteLength")}
                self._view_map[old_index] = self._append_view(self.doc.view_bytes(old_index), copied)
            accessor["bufferView"] = self._view_map[old_index]

    def texture_for_image(self, image_index: int, image_bytes: bytes | None = None, name: str | None = None) -> int:
        sampler = None
        custom = image_bytes is not None
        # Reuse identical original images; baked images are unique per key.
        key = (-1, len(self.images)) if custom else (image_index, None)
        if key in self._texture_map:
            return self._texture_map[key]
        data = image_bytes if custom else self.doc.image_bytes(image_index)
        old_image = self.doc.json["images"][image_index]
        view = self._append_view(data)
        image: dict[str, Any] = {
            "name": name or old_image.get("name", f"image_{image_index}"),
            "bufferView": view,
            "mimeType": old_image.get("mimeType", "image/png"),
        }
        self.images.append(image)
        new_image_index = len(self.images) - 1
        # Copy the sampler of the source texture when there is a 1:1 mapping.
        for old_texture in self.doc.json.get("textures", []):
            if old_texture.get("source") == image_index:
                sampler = old_texture.get("sampler")
                break
        texture: dict[str, Any] = {"source": new_image_index}
        if sampler is not None:
            texture["sampler"] = sampler
        self.textures.append(texture)
        new_index = len(self.textures) - 1
        self._texture_map[key] = new_index
        return new_index


def bake_texture(
    doc: GlbDocument,
    extras: dict[str, Any],
    kind: str,
    base_image_index: int,
) -> tuple[bytes, str]:
    colors = extras.get("colors") or {}
    floats = extras.get("floats") or {}
    raw = doc.image_bytes(base_image_index)
    if kind == "hair":
        pixels = decode_rgba(raw)
        # Hair textures are packed masks, not albedo:
        # R = dyed partition, G = highlight, B = base colour gradient.
        mask = pixels[..., :3]
        color_min = rgb(colors, "_ColorMinR", (0.7, 0.7, 0.7))
        color_max = rgb(colors, "_ColorMaxR", (0.85, 0.85, 0.85))
        part_color = rgb(colors, "_PartColor", (1.0, 1.0, 1.0))
        highlight_color = rgb(colors, "_PaintHighlightDayColor", (1.0, 1.0, 1.0))
        base_mix = np.clip((mask[..., 2] - 0.28) / 0.72, 0.0, 1.0)
        base = color_min[None, None, :] * (1.0 - base_mix[..., None]) + color_max[None, None, :] * base_mix[..., None]
        part = smoothstep(0.55, 0.95, mask[..., 0])
        base = base * (1.0 - part[..., None] * 0.85) + part_color[None, None, :] * part[..., None] * 0.85
        base = base + highlight_color[None, None, :] * mask[..., 1:2] * 0.35
        return encode_png(linear_to_srgb(base), "RGB"), "rgb"
    # cloth / fur: ordinary sRGB albedo with stocking (denier) dye and ILM AO
    # baked in, matching the parameters the game shader used.
    pixels = decode_rgba(raw)
    base_linear = srgb_to_linear(pixels[..., :3])
    alpha = pixels[..., 3:4]
    base_color = rgb(colors, "_BaseColor", (1.0, 1.0, 1.0))
    base_linear = base_linear * base_color[None, None, :]
    keywords = set(extras.get("keywords") or [])
    siwa_texture = extras.get("siwaTexture")
    layer_siwa = float(floats.get("_LayerSiwa", 1.0))
    if siwa_texture is not None and "_SIWA_ON" in keywords and layer_siwa > 0.5:
        denier_raw = doc.image_bytes(doc.texture_image(int(siwa_texture)))
        with Image.open(io.BytesIO(denier_raw)) as denier_image:
            denier_image = denier_image.convert("RGB")
            size = (pixels.shape[1], pixels.shape[0])
            if denier_image.size != size:
                denier_image = denier_image.resize(size, Image.BILINEAR)
            mask = np.clip(np.asarray(denier_image, dtype=np.float32)[..., 0] / 255.0, 0.0, 1.0)
        exponent = max(float(floats.get("_DenierPow", 1.0)), 0.001)
        amount = np.clip(np.power(mask, exponent) * float(floats.get("_DenierMul", 4.0)), 0.0, 1.0) * layer_siwa
        siwa_color = rgb(colors, "_SiwaColor", (0.2, 0.13, 0.15))
        base_linear = base_linear * (1.0 - amount[..., None]) + siwa_color[None, None, :] * amount[..., None]
    ilm_texture = extras.get("ilmTexture")
    if ilm_texture is not None:
        ilm_raw = doc.image_bytes(doc.texture_image(int(ilm_texture)))
        with Image.open(io.BytesIO(ilm_raw)) as ilm_image:
            ilm_image = ilm_image.convert("RGB")
            size = (pixels.shape[1], pixels.shape[0])
            if ilm_image.size != size:
                ilm_image = ilm_image.resize(size, Image.BILINEAR)
            ao = np.asarray(ilm_image, dtype=np.float32)[..., 1:2] / 255.0
        base_linear = base_linear * (0.88 + 0.12 * ao)
    out = np.concatenate([linear_to_srgb(base_linear), alpha], axis=-1)
    return encode_png(out, "RGBA"), "rgba"


def make_mtoon_extension(
    material: dict[str, Any],
    extras: dict[str, Any],
    albedo_texture: int | None,
    original_texture_by_role: dict[str, int | None],
) -> dict[str, Any]:
    kind = extras.get("kind")
    style = STYLE.get(kind, STYLE["face"])
    colors = extras.get("colors") or {}
    shade = style["shade"]
    extension: dict[str, Any] = {
        "specVersion": "1.0",
        "transparentWithZWrite": False,
        "shadeColorFactor": [float(shade[0]), float(shade[1]), float(shade[2])],
        "shadingShiftFactor": float(style["shift"]),
        "shadingToonyFactor": float(style["toony"]),
        "giEqualizationFactor": 0.9,
    }
    if albedo_texture is not None:
        extension["shadeMultiplyTexture"] = {"index": albedo_texture}
    rim_color = rgb(colors, "_RimLightColor", (1.0, 1.0, 1.0))
    rim_scale = float(style["rim_scale"])
    extension["parametricRimColorFactor"] = [float(v * rim_scale) for v in rim_color]
    extension["rimLightingMixFactor"] = 0.0
    extension["parametricRimFresnelPowerFactor"] = float(style["rim_power"])
    extension["parametricRimLiftFactor"] = 0.0
    matcap_role = original_texture_by_role.get("matcap")
    matcap_factor = style.get("matcap_factor")
    if matcap_role is not None and matcap_factor is not None:
        extension["matcapTexture"] = {"index": matcap_role}
        extension["matcapFactor"] = [float(v) for v in matcap_factor]
    outline_width = float(style["outline_width"])
    if outline_width > 0.0 and kind not in ("eyes", "eyebrow", "simplelit"):
        extension["outlineWidthMode"] = "screenCoordinates"
        extension["outlineWidthFactor"] = outline_width
        tint = style.get("outline_tint")
        if tint is None:
            color_min = rgb(colors, "_ColorMinR", (0.45, 0.45, 0.5))
            outline = color_min * 0.45
        else:
            outline = np.array(tint, dtype=np.float32)
        extension["outlineColorFactor"] = [float(v) for v in outline]
        extension["outlineLightingMixFactor"] = 0.0
    return extension


def convert_document(doc: GlbDocument) -> bool:
    json_doc = doc.json
    materials = json_doc.get("materials") or []
    if any(MTOON_EXTENSION in (material.get("extensions") or {}) for material in materials):
        return False

    old_materials = copy.deepcopy(materials)
    repacker = Repacker(doc)
    # Accessors still point at the old buffer views until remapped; remap first.
    repacker.remap_accessor_views()

    new_materials: list[dict[str, Any]] = []
    used_mtoon = False
    for material in old_materials:
        pbr = material.setdefault("pbrMetallicRoughness", {})
        extras = material.get("extras") or {}
        kind = extras.get("kind")
        pbr_texture = pbr.get("baseColorTexture", {}).get("index")
        base_image_index = doc.texture_image(int(pbr_texture)) if pbr_texture is not None else None
        role_textures: dict[str, int | None] = {}
        for role, key in (("matcap", "matcapTexture"), ("ramp", "rampTexture"), ("ilm", "ilmTexture"), ("siwa", "siwaTexture")):
            texture_index = extras.get(key)
            role_textures[role] = int(texture_index) if texture_index is not None else None
        if not kind or kind not in STYLE:
            # Unknown material: keep plain PBR (re-adding its texture).
            if base_image_index is not None:
                pbr["baseColorTexture"] = {"index": repacker.texture_for_image(base_image_index)}
            new_materials.append(material)
            continue

        albedo_image_index = base_image_index
        baked: bytes | None = None
        if kind in BAKE_KINDS and base_image_index is not None:
            baked, _ = bake_texture(doc, extras, kind, base_image_index)
        albedo_texture = None
        if baked is not None and base_image_index is not None:
            sampler_name = f"mtoon_{kind}_{len(repacker.images)}"
            albedo_texture = repacker.texture_for_image(base_image_index, baked, sampler_name)
        elif base_image_index is not None:
            albedo_texture = repacker.texture_for_image(base_image_index)
        if albedo_texture is not None:
            pbr["baseColorTexture"] = {"index": albedo_texture}
        else:
            pbr.pop("baseColorTexture", None)
        # MToon reads the lit colour from baseColorFactor; for baked kinds the
        # base colour is already inside the texture, so keep the factor white.
        if kind in BAKE_KINDS:
            factor = [1.0, 1.0, 1.0, 1.0]
        else:
            base_color = rgb(extras.get("colors") or {}, "_BaseColor", (1.0, 1.0, 1.0))
            factor = [float(base_color[0]), float(base_color[1]), float(base_color[2]), 1.0]
        pbr["baseColorFactor"] = factor
        pbr["metallicFactor"] = 0.0
        pbr["roughnessFactor"] = 1.0

        # Resolve the texture indices used by the MToon extension through the
        # repacker (matcap keeps the original image, albedo uses the baked one).
        mtoon_roles: dict[str, int | None] = {"matcap": None}
        matcap_index = role_textures.get("matcap")
        if matcap_index is not None:
            mtoon_roles["matcap"] = repacker.texture_for_image(doc.texture_image(matcap_index))
        extension = make_mtoon_extension(material, extras, albedo_texture, mtoon_roles)
        material.setdefault("extensions", {})[MTOON_EXTENSION] = extension
        # Alpha: the raw GLB marks translucent cloth overlays as BLEND, which
        # three.js sorts badly; the game look is opaque, so only keep MASK.
        if material.get("alphaMode") == "MASK":
            material["alphaCutoff"] = float(material.get("alphaCutoff", (extras.get("floats") or {}).get("_Cutoff", 0.5)))
        else:
            material.pop("alphaMode", None)
            material.pop("alphaCutoff", None)
        # Drop now-unused texture pointers from extras (provenance stays).
        if isinstance(material.get("extras"), dict):
            for key in ("rampTexture", "ilmTexture", "siwaTexture", "matcapTexture"):
                material["extras"].pop(key, None)
        new_materials.append(material)
        used_mtoon = True

    json_doc["materials"] = new_materials
    json_doc["textures"] = repacker.textures or json_doc.get("textures", [])
    json_doc["images"] = repacker.images or json_doc.get("images", [])
    # Keep samplers that were referenced.
    used_samplers = sorted({tex["sampler"] for tex in json_doc["textures"] if "sampler" in tex})
    if used_samplers and json_doc.get("samplers"):
        old_samplers = json_doc["samplers"]
        remap = {old: new for new, old in enumerate(used_samplers)}
        json_doc["samplers"] = [old_samplers[old] for old in used_samplers]
        for tex in json_doc["textures"]:
            if "sampler" in tex:
                tex["sampler"] = remap[tex["sampler"]]
    while len(repacker.binary) % 4:
        repacker.binary.append(0)
    json_doc["bufferViews"] = repacker.views
    json_doc["buffers"] = [{"byteLength": len(repacker.binary)}]
    if used_mtoon:
        extensions_used = list(json_doc.get("extensionsUsed") or [])
        if MTOON_EXTENSION not in extensions_used:
            extensions_used.append(MTOON_EXTENSION)
        json_doc["extensionsUsed"] = extensions_used
        asset = json_doc.setdefault("asset", {})
        generator = str(asset.get("generator", ""))
        if "MToon" not in generator:
            asset["generator"] = (generator + " + MToon bake").strip(" +")
    doc.binary = bytes(repacker.binary)
    return used_mtoon


def serialize_document(json_doc: dict[str, Any], binary: bytes) -> bytes:
    json_bytes = json.dumps(json_doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    json_bytes += b" " * ((-len(json_bytes)) % 4)
    binary += b"\x00" * ((-len(binary)) % 4)
    total = 12 + 8 + len(json_bytes) + 8 + len(binary)
    return b"".join(
        [
            struct.pack("<4sII", b"glTF", 2, total),
            struct.pack("<I4s", len(json_bytes), b"JSON"),
            json_bytes,
            struct.pack("<I4s", len(binary), b"BIN\x00"),
            binary,
        ]
    )


def convert_glb_file(path: Path) -> bool:
    """Convert one raw GLB in place. Returns True when the file was rewritten."""
    raw = path.read_bytes()
    doc = GlbDocument(raw)
    if not convert_document(doc):
        return False
    output = serialize_document(doc.json, doc.binary)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(output)
    temp.replace(path)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bake raw handbook GLB models into standard VRM MToon materials.")
    parser.add_argument("paths", nargs="*", type=Path, help="GLB files or directories (default: data/models)")
    parser.add_argument("--models-dir", type=Path, default=None, help="models directory (default: azur_promilia/data/models)")
    parser.add_argument("--manifest", type=Path, default=None, help="model_manifest.json to refresh")
    args = parser.parse_args(argv)
    data_dir = Path(__file__).resolve().parent.parent / "data"
    models_dir = (args.models_dir or (args.paths[0] if args.paths and args.paths[0].is_dir() else data_dir / "models")).resolve()
    targets = args.paths or [models_dir]
    files: list[Path] = []
    for target in targets:
        target = target.resolve()
        if target.is_dir():
            files.extend(sorted(target.rglob("*.glb")))
        elif target.is_file():
            files.append(target)
    manifest_path = (args.manifest or (models_dir.parent / "model_manifest.json")).resolve()
    changed = 0
    skipped = 0
    for path in files:
        try:
            if convert_glb_file(path):
                changed += 1
                print(f"[baked] {path.relative_to(models_dir) if path.is_relative_to(models_dir) else path}", flush=True)
            else:
                skipped += 1
        except Exception as error:  # noqa: BLE001 - report per-file failures and continue
            print(f"[fail] {path}: {error}", file=sys.stderr, flush=True)
            return 1
    if manifest_path.is_file():
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        for model in data.get("models", []):
            file_path = manifest_path.parent / model.get("file", "")
            if file_path.is_file():
                stat = file_path.stat()
                model["bytes"] = stat.st_size
                model["mtime"] = int(stat.st_mtime)
        temp = manifest_path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        temp.replace(manifest_path)
    print(f"MToon: baked {changed}, already converted {skipped}, total {len(files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
