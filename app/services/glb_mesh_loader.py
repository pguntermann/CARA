"""Load triangle meshes from binary glTF (.glb) chess-piece models."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


_COMPONENT_FORMATS = {
    5120: ("b", 1),
    5121: ("B", 1),
    5122: ("h", 2),
    5123: ("H", 2),
    5125: ("I", 4),
    5126: ("f", 4),
}
_TYPE_COUNTS = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
}


@dataclass(frozen=True)
class GlbMesh:
    """Indexed triangle mesh with optional UVs, tangents, and textures."""

    positions: Tuple[float, ...]
    normals: Tuple[float, ...]
    uvs: Tuple[float, ...]
    tangents: Tuple[float, ...]
    indices: Tuple[int, ...]
    base_color: Tuple[float, float, float]
    albedo_png: Optional[bytes]
    normal_png: Optional[bytes]


def load_glb_mesh(path: Path, fallback_color: Sequence[float] = (0.8, 0.8, 0.8)) -> GlbMesh:
    """Read the first mesh primitive from a GLB file."""
    data = Path(path).read_bytes()
    if len(data) < 12:
        raise ValueError(f"GLB file is too small: {path}")
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2:
        raise ValueError(f"Unsupported GLB header in {path}")
    if length > len(data):
        raise ValueError(f"Truncated GLB file: {path}")

    json_doc: Optional[Dict[str, Any]] = None
    bin_chunk = b""
    offset = 12
    while offset + 8 <= length:
        chunk_len, chunk_type = struct.unpack_from("<I4s", data, offset)
        offset += 8
        chunk = data[offset : offset + chunk_len]
        offset += chunk_len
        if chunk_type == b"JSON":
            json_doc = json.loads(chunk.decode("utf-8"))
        elif chunk_type == b"BIN\x00":
            bin_chunk = chunk
    if json_doc is None:
        raise ValueError(f"GLB JSON chunk missing: {path}")

    meshes = json_doc.get("meshes") or []
    if not meshes:
        raise ValueError(f"GLB has no meshes: {path}")
    primitives = meshes[0].get("primitives") or []
    if not primitives:
        raise ValueError(f"GLB mesh has no primitives: {path}")
    prim = primitives[0]
    attrs = prim.get("attributes") or {}
    if "POSITION" not in attrs:
        raise ValueError(f"GLB mesh is missing POSITION: {path}")

    positions = _read_accessor(json_doc, bin_chunk, int(attrs["POSITION"]))
    indices = _read_indices(json_doc, bin_chunk, prim)
    if "NORMAL" in attrs:
        normals = _read_accessor(json_doc, bin_chunk, int(attrs["NORMAL"]))
    else:
        normals = _compute_normals(positions, indices)
    if "TEXCOORD_0" in attrs:
        uvs = _read_accessor(json_doc, bin_chunk, int(attrs["TEXCOORD_0"]))
    else:
        uvs = [0.0] * ((len(positions) // 3) * 2)
    color = _material_color(json_doc, prim, fallback_color)
    albedo = _material_texture_png(json_doc, bin_chunk, prim, "baseColorTexture")
    normal_png = _material_texture_png(json_doc, bin_chunk, prim, "normalTexture")
    tangents = _compute_tangents(positions, normals, uvs, indices)
    return GlbMesh(
        positions=tuple(positions),
        normals=tuple(normals),
        uvs=tuple(uvs),
        tangents=tuple(tangents),
        indices=tuple(indices),
        base_color=color,
        albedo_png=albedo,
        normal_png=normal_png,
    )


def _read_indices(doc: Dict[str, Any], blob: bytes, prim: Dict[str, Any]) -> List[int]:
    if "indices" in prim:
        values = _read_accessor(doc, blob, int(prim["indices"]))
        return [int(v) for v in values]
    positions = _read_accessor(doc, blob, int(prim["attributes"]["POSITION"]))
    return list(range(len(positions) // 3))


def _read_accessor(doc: Dict[str, Any], blob: bytes, index: int) -> List[float]:
    accessor = doc["accessors"][index]
    view = doc["bufferViews"][int(accessor["bufferView"])]
    fmt, size = _COMPONENT_FORMATS[int(accessor["componentType"])]
    count = int(accessor["count"])
    comps = _TYPE_COUNTS[str(accessor["type"])]
    stride = int(view.get("byteStride") or (size * comps))
    start = int(view.get("byteOffset") or 0) + int(accessor.get("byteOffset") or 0)
    values: List[float] = []
    unpack = struct.Struct("<" + fmt * comps).unpack_from
    for i in range(count):
        values.extend(float(v) for v in unpack(blob, start + i * stride))
    return values


def _material_color(
    doc: Dict[str, Any],
    prim: Dict[str, Any],
    fallback: Sequence[float],
) -> Tuple[float, float, float]:
    materials = doc.get("materials") or []
    material_index = prim.get("material")
    if material_index is None or int(material_index) >= len(materials):
        return (float(fallback[0]), float(fallback[1]), float(fallback[2]))
    pbr = (materials[int(material_index)].get("pbrMetallicRoughness") or {})
    factor = pbr.get("baseColorFactor") or fallback
    return (float(factor[0]), float(factor[1]), float(factor[2]))


def _material_texture_png(
    doc: Dict[str, Any],
    blob: bytes,
    prim: Dict[str, Any],
    slot: str,
) -> Optional[bytes]:
    materials = doc.get("materials") or []
    material_index = prim.get("material")
    if material_index is None or int(material_index) >= len(materials):
        return None
    material = materials[int(material_index)]
    if slot == "baseColorTexture":
        texture_info = (material.get("pbrMetallicRoughness") or {}).get("baseColorTexture")
    else:
        texture_info = material.get(slot)
    if not isinstance(texture_info, dict) or "index" not in texture_info:
        return None
    textures = doc.get("textures") or []
    texture_index = int(texture_info["index"])
    if texture_index >= len(textures):
        return None
    source = textures[texture_index].get("source")
    if source is None:
        return None
    images = doc.get("images") or []
    image_index = int(source)
    if image_index >= len(images):
        return None
    image = images[image_index]
    if "bufferView" not in image:
        return None
    view = doc["bufferViews"][int(image["bufferView"])]
    start = int(view.get("byteOffset") or 0)
    length = int(view.get("byteLength") or 0)
    return bytes(blob[start : start + length])


def _compute_tangents(
    positions: Sequence[float],
    normals: Sequence[float],
    uvs: Sequence[float],
    indices: Sequence[int],
) -> List[float]:
    vertex_count = len(positions) // 3
    tan_acc = [0.0] * (vertex_count * 3)
    bit_acc = [0.0] * (vertex_count * 3)
    for i in range(0, len(indices), 3):
        i0, i1, i2 = int(indices[i]), int(indices[i + 1]), int(indices[i + 2])
        p0, p1, p2 = i0 * 3, i1 * 3, i2 * 3
        uv0, uv1, uv2 = i0 * 2, i1 * 2, i2 * 2
        e1x = positions[p1] - positions[p0]
        e1y = positions[p1 + 1] - positions[p0 + 1]
        e1z = positions[p1 + 2] - positions[p0 + 2]
        e2x = positions[p2] - positions[p0]
        e2y = positions[p2 + 1] - positions[p0 + 1]
        e2z = positions[p2 + 2] - positions[p0 + 2]
        du1 = uvs[uv1] - uvs[uv0]
        dv1 = uvs[uv1 + 1] - uvs[uv0 + 1]
        du2 = uvs[uv2] - uvs[uv0]
        dv2 = uvs[uv2 + 1] - uvs[uv0 + 1]
        denom = du1 * dv2 - du2 * dv1
        if abs(denom) < 1e-12:
            continue
        inv = 1.0 / denom
        tx = (e1x * dv2 - e2x * dv1) * inv
        ty = (e1y * dv2 - e2y * dv1) * inv
        tz = (e1z * dv2 - e2z * dv1) * inv
        bx = (e2x * du1 - e1x * du2) * inv
        by = (e2y * du1 - e1y * du2) * inv
        bz = (e2z * du1 - e1z * du2) * inv
        for vertex in (i0, i1, i2):
            base = vertex * 3
            tan_acc[base] += tx
            tan_acc[base + 1] += ty
            tan_acc[base + 2] += tz
            bit_acc[base] += bx
            bit_acc[base + 1] += by
            bit_acc[base + 2] += bz

    tangents: List[float] = []
    for i in range(vertex_count):
        nx, ny, nz = normals[i * 3], normals[i * 3 + 1], normals[i * 3 + 2]
        tx, ty, tz = tan_acc[i * 3], tan_acc[i * 3 + 1], tan_acc[i * 3 + 2]
        dot = nx * tx + ny * ty + nz * tz
        tx -= nx * dot
        ty -= ny * dot
        tz -= nz * dot
        length = (tx * tx + ty * ty + tz * tz) ** 0.5
        if length <= 1e-12:
            ax, ay, az = (0.0, 1.0, 0.0) if abs(ny) < 0.9 else (1.0, 0.0, 0.0)
            tx = ny * az - nz * ay
            ty = nz * ax - nx * az
            tz = nx * ay - ny * ax
            length = (tx * tx + ty * ty + tz * tz) ** 0.5
        if length > 0.0:
            tx, ty, tz = tx / length, ty / length, tz / length
        else:
            tx, ty, tz = 1.0, 0.0, 0.0
        bx, by, bz = bit_acc[i * 3], bit_acc[i * 3 + 1], bit_acc[i * 3 + 2]
        cx = ny * tz - nz * ty
        cy = nz * tx - nx * tz
        cz = nx * ty - ny * tx
        handed = 1.0 if (cx * bx + cy * by + cz * bz) >= 0.0 else -1.0
        tangents.extend((tx, ty, tz, handed))
    return tangents


def _compute_normals(positions: Sequence[float], indices: Sequence[int]) -> List[float]:
    normals = [0.0] * len(positions)
    for i in range(0, len(indices), 3):
        i0, i1, i2 = indices[i] * 3, indices[i + 1] * 3, indices[i + 2] * 3
        ax, ay, az = positions[i0], positions[i0 + 1], positions[i0 + 2]
        bx, by, bz = positions[i1], positions[i1 + 1], positions[i1 + 2]
        cx, cy, cz = positions[i2], positions[i2 + 1], positions[i2 + 2]
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx - ax, cy - ay, cz - az
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        for base in (i0, i1, i2):
            normals[base] += nx
            normals[base + 1] += ny
            normals[base + 2] += nz
    for i in range(0, len(normals), 3):
        nx, ny, nz = normals[i], normals[i + 1], normals[i + 2]
        length = (nx * nx + ny * ny + nz * nz) ** 0.5
        if length > 0.0:
            normals[i] = nx / length
            normals[i + 1] = ny / length
            normals[i + 2] = nz / length
        else:
            normals[i + 1] = 1.0
    return normals
