"""Parse -> dedup -> GeoJSON. Funções puras, sem I/O, testáveis sem rede.

Schema real da API ITS (ver docs/api-notes.md), não o da referência:
id_veiculo (não 'ordem'), servico (não 'linha'), datetime ISO 8601 UTC
(não 'datahora' em Unix ms), latitude/longitude já são float.
O feed BRT tem schema próprio: parse_brt.
"""
from dataclasses import dataclass
from datetime import datetime

RIO_LAT_MIN, RIO_LAT_MAX = -23.1, -22.7
RIO_LON_MIN, RIO_LON_MAX = -43.8, -43.1


@dataclass(frozen=True)
class Bus:
    id: str
    linha: str
    lat: float
    lon: float
    vel: float
    ts: int  # epoch segundos, UTC
    modo: str = "onibus"  # "onibus" (SPPO) | "brt"


def _parse_ts(raw: str) -> int:
    # A ITS manda 'datetime' em UTC de verdade ("Sempre em UTC" no OpenAPI; conferido contra o
    # relógio em 2026-12-19). A API antiga rotulava 'Z' com hora de Brasília e exigia trocar
    # por -03:00: não repetir esse truque aqui. Ver docs/decisions.md.
    return int(datetime.fromisoformat(raw).timestamp())


def _in_rio(lat: float, lon: float) -> bool:
    return RIO_LAT_MIN <= lat <= RIO_LAT_MAX and RIO_LON_MIN <= lon <= RIO_LON_MAX


def parse_records(raw: list[dict]) -> list[Bus]:
    buses = []
    for r in raw:
        try:
            id_ = r["id_veiculo"]
            linha = r["servico"]
            if not id_ or not linha:
                continue
            lat, lon = float(r["latitude"]), float(r["longitude"])
            if lat == 0 or lon == 0:
                continue
            if not _in_rio(lat, lon):
                continue
            ts = _parse_ts(r["datetime"])
            vel = float(r.get("velocidade") or 0)
            buses.append(Bus(id=id_, linha=linha, lat=lat, lon=lon, vel=vel, ts=ts))
        except (KeyError, TypeError, ValueError):
            continue
    return buses


def parse_brt(raw: list[dict]) -> list[Bus]:
    """Feed dados.mobilidade.rio/gps/brt: codigo, linha, dataHora em epoch ms (UTC real)."""
    buses = []
    for r in raw:
        try:
            id_, linha = str(r["codigo"] or ""), str(r["linha"] or "")
            lat, lon = float(r["latitude"]), float(r["longitude"])
            if not id_ or not linha or not _in_rio(lat, lon):
                continue
            ts = int(r["dataHora"]) // 1000
            vel = float(r.get("velocidade") or 0)
            buses.append(Bus(id=id_, linha=linha, lat=lat, lon=lon, vel=vel, ts=ts, modo="brt"))
        except (KeyError, TypeError, ValueError):
            continue
    return buses


def drop_stale(buses: list[Bus], max_age_s: int, now: int) -> list[Bus]:
    return [b for b in buses if now - b.ts <= max_age_s]


def to_geojson(buses: list[Bus]) -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [round(b.lon, 5), round(b.lat, 5)]},
                "properties": {"id": b.id, "linha": b.linha, "vel": b.vel, "ts": b.ts, "modo": b.modo},
            }
            for b in buses
        ],
    }
