"""SIRGAS 2000 / UTM para latitude e longitude, e de volta, pela série de Krüger (precisão de milímetro).

O elipsoide do SIRGAS 2000 é o GRS80. Não faz troca de datum: SAD 69 e Córrego Alegre ficam de fora.
"""
from __future__ import annotations

import math

A, F = 6378137.0, 1 / 298.257222101
K0, E0 = .9996, 500000.0
_N = F / (2 - F)
_RADIUS = A / (1 + _N) * (1 + _N ** 2 / 4 + _N ** 4 / 64)
_ALPHA = (_N / 2 - 2 * _N ** 2 / 3 + 5 * _N ** 3 / 16 + 41 * _N ** 4 / 180, 13 * _N ** 2 / 48 - 3 * _N ** 3 / 5 + 557 * _N ** 4 / 1440, 61 * _N ** 3 / 240 - 103 * _N ** 4 / 140, 49561 * _N ** 4 / 161280)
_BETA = (_N / 2 - 2 * _N ** 2 / 3 + 37 * _N ** 3 / 96 - _N ** 4 / 360, _N ** 2 / 48 + _N ** 3 / 15 - 437 * _N ** 4 / 1440, 17 * _N ** 3 / 480 - 37 * _N ** 4 / 840, 4397 * _N ** 4 / 161280)

# Código EPSG -> (fuso, hemisfério). São os fusos que cobrem o Brasil.
ZONES = {31976: (22, 'N'), 31974: (20, 'N'), 31975: (21, 'N'), 31973: (19, 'N'), 31978: (18, 'S'), 31979: (19, 'S'), 31980: (20, 'S'), 31981: (21, 'S'), 31982: (22, 'S'),
         31983: (23, 'S'), 31984: (24, 'S'), 31985: (25, 'S')}


def zone_of(crs: str) -> tuple[int, str]:
    code = int(crs.upper().removeprefix('EPSG:')) if crs.upper().startswith('EPSG:') and crs[5:].isdigit() else 0
    if code not in ZONES:
        raise ValueError('Escolha um fuso UTM do SIRGAS 2000.')
    return ZONES[code]


def crs_name(crs: str) -> str:
    zone, half = zone_of(crs)
    return f'SIRGAS 2000 / UTM {zone}{half}'


def central_meridian(crs: str) -> float:
    return zone_of(crs)[0] * 6 - 183


def to_geographic(crs: str, easting: float, northing: float) -> tuple[float, float, float]:
    """Latitude, longitude e convergência meridiana, em graus."""
    south = zone_of(crs)[1] == 'S'
    xi = (northing - (10_000_000 if south else 0)) / (K0 * _RADIUS)
    eta = (easting - E0) / (K0 * _RADIUS)
    x = xi - sum(b * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, b in enumerate(_BETA, 1))
    y = eta - sum(b * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, b in enumerate(_BETA, 1))
    chi = math.asin(math.sin(x) / math.cosh(y))
    # Latitude conforme -> geodésica, por iteração.
    e = math.sqrt(F * (2 - F))
    phi = chi
    for _ in range(12):
        phi = 2 * math.atan(math.tan(math.pi / 4 + chi / 2) * ((1 + e * math.sin(phi)) / (1 - e * math.sin(phi))) ** (e / 2)) - math.pi / 2
    delta = math.atan2(math.sinh(y), math.cos(x))
    return math.degrees(phi), central_meridian(crs) + math.degrees(delta), math.degrees(math.atan(math.tan(delta) * math.sin(phi)))


def to_projected(crs: str, latitude: float, longitude: float) -> tuple[float, float]:
    south = zone_of(crs)[1] == 'S'
    phi, delta = math.radians(latitude), math.radians(longitude - central_meridian(crs))
    e = math.sqrt(F * (2 - F))
    t = math.sinh(math.atanh(math.sin(phi)) - e * math.atanh(e * math.sin(phi)))
    xi, eta = math.atan2(t, math.cos(delta)), math.atanh(math.sin(delta) / math.sqrt(1 + t * t))
    x = xi + sum(a * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, a in enumerate(_ALPHA, 1))
    y = eta + sum(a * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, a in enumerate(_ALPHA, 1))
    return E0 + K0 * _RADIUS * y, (10_000_000 if south else 0) + K0 * _RADIUS * x
