"""Sólidos fechados a partir das malhas do IFC, para conferir conflitos por volume.

Malhas de IFC reais chegam com vértices repetidos, faces viradas para dentro e
peças com vários corpos. O ``manifold3d`` recusa ou inverte essas malhas; aqui
elas são soldadas e orientadas antes do cálculo. O que não fecha não é tratado
como "sem conflito": ``closed_solid`` devolve ``None`` e quem chama registra o par
como não conferido.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

# Vértices do mesmo ponto chegam com ruído de ponto flutuante; 1 µm não une peças distintas.
_WELD_DIGITS = 6
MIN_COMMON_VOLUME_M3 = 1e-9


def bounds(mesh: Any) -> tuple[np.ndarray, np.ndarray]:
    points = np.asarray(mesh[0], dtype=np.float64).reshape(-1, 3)
    return points.min(axis=0), points.max(axis=0)


def overlapping_pairs(meshes_a: dict, meshes_b: dict, margin: float = 0.0):
    """Pares cujas caixas se tocam. É só um filtro: nunca decide que há conflito."""
    if not meshes_a or not meshes_b:
        return
    keys_b = list(meshes_b)
    boxes = [bounds(meshes_b[key]) for key in keys_b]
    low = np.array([box[0] for box in boxes]) - margin
    high = np.array([box[1] for box in boxes]) + margin
    for key_a, mesh in meshes_a.items():
        min_a, max_a = bounds(mesh)
        hits = np.nonzero(((low <= max_a) & (high >= min_a)).all(axis=1))[0]
        for index in hits:
            yield key_a, keys_b[index]


def closed_solid(vertices: Any, faces: Any):
    """Sólido ``Manifold`` com volume positivo, ou ``None`` se a malha não fecha."""
    import trimesh
    from manifold3d import Error, Manifold, Mesh64, OpType

    points = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    # Longe da origem (coordenadas UTM) a precisão cai; trabalhamos na posição local.
    origin = points.mean(axis=0) if len(points) else np.zeros(3)
    mesh = trimesh.Trimesh(points - origin, np.asarray(faces, dtype=np.int64).reshape(-1, 3), process=False)
    mesh.merge_vertices(digits_vertex=_WELD_DIGITS)
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.update_faces(mesh.unique_faces())
    mesh.remove_unreferenced_vertices()
    if mesh.is_empty:
        return None

    bodies = []
    for body in mesh.split(only_watertight=False):
        if not body.is_watertight:
            return None
        trimesh.repair.fix_winding(body)
        volume = float(body.volume)
        if not np.isfinite(volume) or abs(volume) <= MIN_COMMON_VOLUME_M3:
            return None
        bodies.append((abs(volume), volume < 0, body))
    if not bodies:
        return None
    bodies.sort(key=lambda item: -item[0])

    # A orientação do corpo maior define o que é "para fora" nesta peça. Um corpo
    # com orientação contrária dentro dele é um vazio (caixa oca), não um cheio.
    inverted = bodies[0][1]
    outer = bodies[0][2].bounds
    filled, voids = [], []
    for _, negative, body in bodies:
        is_void = negative != inverted and bool(
            (body.bounds[0] > outer[0]).all() and (body.bounds[1] < outer[1]).all()
        )
        triangles = body.faces[:, ::-1] if negative else body.faces
        solid = Manifold(Mesh64(
            np.ascontiguousarray(body.vertices, dtype=np.float64),
            np.ascontiguousarray(triangles, dtype=np.uint64),
        ))
        if solid.status() != Error.NoError or solid.volume() <= 0:
            return None
        (voids if is_void else filled).append(solid)
    result = filled[0] if len(filled) == 1 else Manifold.batch_boolean(filled, OpType.Add)
    for void in voids:
        result = result - void
    return result.translate(origin.tolist())


@dataclass(frozen=True)
class SolidOverlap:
    p1: list[float]
    p2: list[float]
    depth: float
    volume: float


def solid_overlap(left: Any, right: Any) -> SolidOverlap | None:
    """Volume em comum e a menor espessura dele, medida nas direções das faces."""
    common = left ^ right
    volume = float(common.volume())
    if common.is_empty() or volume <= MIN_COMMON_VOLUME_M3:
        return None
    mesh = common.to_mesh64()
    points = np.asarray(mesh.vert_properties)[:, :3]
    triangles = points[mesh.tri_verts]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    normals = normals[lengths > 0] / lengths[lengths > 0, None]
    if not len(normals):
        return None
    directions = np.unique(np.round(normals, 6), axis=0)
    spans = np.ptp(points @ directions.T, axis=0)
    best = int(np.argmin(spans))
    depth, axis = float(spans[best]), directions[best]
    center = points.mean(axis=0)
    return SolidOverlap(
        p1=(center - axis * depth / 2).tolist(),
        p2=(center + axis * depth / 2).tolist(),
        depth=depth,
        volume=volume,
    )
