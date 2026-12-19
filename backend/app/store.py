import asyncio
import logging
import time
from datetime import datetime, timezone

import httpx

from . import config
from .transform import Bus, drop_stale, parse_brt, parse_records, to_geojson
from .upstream import fetch_brt, fetch_sppo

log = logging.getLogger("uvicorn.error")

# modo -> (busca, parser). As duas frotas aparecem juntas no mapa, com cor por modo.
FLEETS = {"onibus": (fetch_sppo, parse_records), "brt": (fetch_brt, parse_brt)}


class BusStore:
    """Snapshot em memória, uma frota por modo, cada uma mesclada por id entre polls (a ITS
    só devolve o minuto corrente, então cada poll vê uma fatia e o merge converge para a frota
    quase inteira). Frotas em dicts separados: ids de SPPO e BRT não colidem.

    Uma fonte que falha não derruba a outra: a frota dela some aos poucos, conforme as posições
    passam de STALE_AFTER_S. Só quando as duas falham o snapshot fica congelado inteiro."""

    def __init__(self):
        self._fleets: dict[str, dict[str, Bus]] = {modo: {} for modo in FLEETS}
        self.live: dict[str, bool] = {modo: False for modo in FLEETS}  # último poll trouxe dado?
        self.fetched_at: datetime | None = None
        self.source_ok = False

    def _snapshot(self) -> list[Bus]:
        return [b for fleet in self._fleets.values() for b in fleet.values()]

    def _age_s(self) -> float | None:
        if self.fetched_at is None:
            return None
        return (datetime.now(timezone.utc) - self.fetched_at).total_seconds()

    def _envelope(self) -> dict:
        age = self._age_s()
        return {
            "fetched_at": self.fetched_at.isoformat() if self.fetched_at else None,
            "age_s": round(age, 1) if age is not None else None,
            "stale": age is None or age > config.STALE_ENVELOPE_S,
        }

    def get_buses_geojson(self, linha_prefix: str | None) -> dict:
        buses = self._snapshot()
        if linha_prefix:
            prefix = linha_prefix.upper()
            buses = [b for b in buses if b.linha.upper().startswith(prefix)]
        geo = to_geojson(buses)
        geo.update(self._envelope())
        return geo

    def health(self) -> dict:
        age = self._age_s()
        return {
            "status": "ok" if all(self.live.values()) else "degraded",
            "fetched_at": self.fetched_at.isoformat() if self.fetched_at else None,
            "age_s": round(age, 1) if age is not None else None,
            "vehicles": len(self._snapshot()),
            "por_modo": {modo: len(fleet) for modo, fleet in self._fleets.items()},
            "live": self.live,
            "source_ok": self.source_ok,
        }

    async def _poll_once(self, client: httpx.AsyncClient) -> None:
        """Uma rodada, as duas fontes em paralelo. Levanta se nenhuma serviu; quem chama faz backoff."""
        results = await asyncio.gather(*(fetch(client) for fetch, _ in FLEETS.values()), return_exceptions=True)
        parsed: dict[str, list[Bus]] = {}
        for (modo, (_, parse)), raw in zip(FLEETS.items(), results):
            if isinstance(raw, Exception):
                log.warning("%s falhou", modo, exc_info=raw)
                parsed[modo] = []
            else:
                parsed[modo] = parse(raw)
            self.live[modo] = bool(parsed[modo])
        if not any(parsed.values()):
            raise RuntimeError("SPPO e BRT sem nenhum veículo válido")
        now = int(time.time())
        for modo, buses in parsed.items():
            fleet = self._fleets[modo]
            for b in buses:
                cur = fleet.get(b.id)
                if cur is None or b.ts > cur.ts:
                    fleet[b.id] = b
            self._fleets[modo] = {b.id: b for b in drop_stale(list(fleet.values()), config.STALE_AFTER_S, now)}
        self.fetched_at = datetime.now(timezone.utc)
        self.source_ok = True

    async def poll_forever(self, client: httpx.AsyncClient) -> None:
        backoff = config.POLL_INTERVAL_S
        while True:
            try:
                await self._poll_once(client)
                backoff = config.POLL_INTERVAL_S
            except Exception:
                log.warning("poll falhou; mantendo último snapshot", exc_info=True)
                self.source_ok = False
                backoff = min(backoff * 2, config.POLL_MAX_BACKOFF_S)
            await asyncio.sleep(backoff)
