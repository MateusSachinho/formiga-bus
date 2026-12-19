import asyncio
import logging
import time
from datetime import datetime, timezone

import httpx

from . import config
from .transform import Bus, drop_stale, parse_brt, parse_records, to_geojson
from .upstream import fetch_brt, fetch_sppo

log = logging.getLogger("uvicorn.error")


class BusStore:
    """Snapshot em memória, mesclado por id_veiculo entre polls (a ITS só devolve o minuto
    corrente, então cada poll vê uma fatia e o merge converge para a frota quase inteira).

    Fonte: SPPO (todas as linhas) é a primária e é tentada em todo poll, então o app volta
    sozinho quando ela volta. BRT é o fallback quando o SPPO some de verdade. `source` diz
    qual está no ar."""

    def __init__(self):
        self._by_id: dict[str, Bus] = {}
        self.fetched_at: datetime | None = None
        self.source_ok = False
        self.source: str | None = None  # "sppo" | "brt"

    def _snapshot(self) -> list[Bus]:
        return list(self._by_id.values())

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
            "source": self.source,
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
            "status": "ok" if self.source_ok and self.source == "sppo" else "degraded",
            "fetched_at": self.fetched_at.isoformat() if self.fetched_at else None,
            "age_s": round(age, 1) if age is not None else None,
            "vehicles": len(self._by_id),
            "source_ok": self.source_ok,
            "source": self.source,
        }

    async def _poll_once(self, client: httpx.AsyncClient) -> None:
        """Uma rodada. Levanta se nenhuma fonte serviu; quem chama faz backoff."""
        try:
            buses = parse_records(await fetch_sppo(client))
            if not buses:
                raise ValueError("SPPO respondeu sem nenhum veículo válido")
            source = "sppo"
        except Exception:
            age = self._age_s()
            if self.source == "sppo" and age is not None and age <= config.STALE_ENVELOPE_S:
                raise  # falha pontual: segura o snapshot SPPO em vez de piscar ~2.500 -> ~300 pontos
            log.warning("SPPO indisponível; caindo pro BRT", exc_info=True)
            buses = parse_brt(await fetch_brt(client))
            if not buses:
                raise ValueError("BRT respondeu sem nenhum veículo válido")
            source = "brt"
        if source != self.source:
            self._by_id = {}  # não mistura frotas de fontes diferentes
        for b in buses:
            cur = self._by_id.get(b.id)
            if cur is None or b.ts > cur.ts:
                self._by_id[b.id] = b
        fresh = drop_stale(self._snapshot(), config.STALE_AFTER_S, int(time.time()))
        self._by_id = {b.id: b for b in fresh}
        self.fetched_at = datetime.now(timezone.utc)
        self.source = source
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
