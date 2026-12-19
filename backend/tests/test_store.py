"""Poll de uma rodada contra upstream falso (httpx.MockTransport): SPPO primário, BRT fallback."""
import asyncio
import time
from datetime import datetime, timezone

import httpx

from app import upstream
from app.store import BusStore


def _its_row(id_, linha="554"):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # ITS: UTC de verdade
    return {"id_veiculo": id_, "servico": linha, "latitude": -22.9, "longitude": -43.2,
            "velocidade": 10.0, "datetime": now}


def _brt_row(codigo, linha="22"):
    return {"codigo": codigo, "linha": linha, "latitude": -23.0, "longitude": -43.3,
            "velocidade": 0, "dataHora": int(time.time() * 1000)}


def _client(sppo, brt):
    """sppo/brt: função(request) -> httpx.Response. Conta as chamadas em calls."""
    calls = {"sppo": 0, "brt": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith(upstream.SPPO_URL):
            calls["sppo"] += 1
            return sppo(request)
        if str(request.url).startswith(upstream.BRT_URL):
            calls["brt"] += 1
            return brt(request)
        return httpx.Response(500)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), calls


def _sppo_ok(ids):
    return lambda req: httpx.Response(200, json={"data": [_its_row(i) for i in ids], "next_cursor": None})


def _down(req):
    return httpx.Response(404, json={"message": "no Route matched with those values"})


def _brt_ok(req):
    return httpx.Response(200, json={"veiculos": [_brt_row("901008"), _brt_row("901015")]})


def _poll(store, client):
    asyncio.run(store._poll_once(client))


def test_sppo_no_ar_usa_sppo_e_nem_chama_brt():
    store = BusStore()
    client, calls = _client(_sppo_ok(["A1", "A2", "A3"]), _brt_ok)
    _poll(store, client)
    geo = store.get_buses_geojson(None)
    assert geo["source"] == "sppo"
    assert len(geo["features"]) == 3
    assert calls["brt"] == 0
    assert store.health()["status"] == "ok"


def test_sppo_pagina_pelo_cursor():
    pages = {None: (["A1", "A2"], "c2"), "c2": (["A3"], None)}

    def sppo(req):
        ids, nxt = pages[req.url.params.get("cursor")]
        return httpx.Response(200, json={"data": [_its_row(i) for i in ids], "next_cursor": nxt})

    store = BusStore()
    client, calls = _client(sppo, _brt_ok)
    _poll(store, client)
    assert calls["sppo"] == 2
    assert len(store.get_buses_geojson(None)["features"]) == 3


def test_sppo_fora_do_ar_cai_pro_brt():
    store = BusStore()
    client, _ = _client(_down, _brt_ok)
    _poll(store, client)
    geo = store.get_buses_geojson(None)
    assert geo["source"] == "brt"
    assert {f["properties"]["id"] for f in geo["features"]} == {"901008", "901015"}
    assert store.health()["status"] == "degraded"


def test_sppo_vazio_conta_como_fora_do_ar():
    store = BusStore()
    client, _ = _client(_sppo_ok([]), _brt_ok)
    _poll(store, client)
    assert store.source == "brt"


def test_volta_pro_sppo_sozinho_e_descarta_frota_do_brt():
    store = BusStore()
    client, _ = _client(_down, _brt_ok)
    _poll(store, client)
    assert store.source == "brt"
    client, _ = _client(_sppo_ok(["A1"]), _brt_ok)
    _poll(store, client)
    geo = store.get_buses_geojson(None)
    assert geo["source"] == "sppo"
    assert [f["properties"]["id"] for f in geo["features"]] == ["A1"]  # nada do BRT misturado


def test_falha_pontual_do_sppo_segura_snapshot_sem_piscar_pro_brt():
    store = BusStore()
    client, _ = _client(_sppo_ok(["A1", "A2"]), _brt_ok)
    _poll(store, client)
    client, calls = _client(_down, _brt_ok)
    try:
        _poll(store, client)
        raise AssertionError("deveria levantar pro poll_forever fazer backoff")
    except httpx.HTTPStatusError:
        pass
    assert calls["brt"] == 0
    assert store.source == "sppo" and len(store.get_buses_geojson(None)["features"]) == 2
