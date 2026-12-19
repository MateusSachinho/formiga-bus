"""Poll de uma rodada contra upstream falso (httpx.MockTransport): SPPO e BRT juntos, cada um com seu modo."""
import asyncio
import time
from datetime import datetime, timezone

import httpx
import pytest

from app import upstream
from app.store import BusStore
from app.transform import Bus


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


def _brt_ok(codigos):
    return lambda req: httpx.Response(200, json={"veiculos": [_brt_row(c) for c in codigos]})


def _down(req):
    return httpx.Response(404, json={"message": "no Route matched with those values"})


def _poll(store, client):
    asyncio.run(store._poll_once(client))


def _modos(store):
    return sorted((f["properties"]["modo"], f["properties"]["id"]) for f in store.get_buses_geojson(None)["features"])


def test_mostra_as_duas_frotas_com_modo_e_ids_iguais_nao_colidem():
    store = BusStore()
    client, _ = _client(_sppo_ok(["A1", "901008"]), _brt_ok(["901008", "901015"]))
    _poll(store, client)
    assert _modos(store) == [("brt", "901008"), ("brt", "901015"), ("onibus", "901008"), ("onibus", "A1")]
    h = store.health()
    assert h["status"] == "ok" and h["por_modo"] == {"onibus": 2, "brt": 2} and h["vehicles"] == 4


def test_sppo_pagina_pelo_cursor():
    pages = {None: (["A1", "A2"], "c2"), "c2": (["A3"], None)}

    def sppo(req):
        ids, nxt = pages[req.url.params.get("cursor")]
        return httpx.Response(200, json={"data": [_its_row(i) for i in ids], "next_cursor": nxt})

    store = BusStore()
    client, calls = _client(sppo, _brt_ok([]))
    _poll(store, client)
    assert calls["sppo"] == 2
    assert store.health()["por_modo"]["onibus"] == 3


def test_sppo_fora_do_ar_brt_segue_e_status_degradado():
    store = BusStore()
    client, _ = _client(_down, _brt_ok(["901008"]))
    _poll(store, client)
    assert _modos(store) == [("brt", "901008")]
    assert store.health()["status"] == "degraded"
    assert store.live == {"onibus": False, "brt": True}


def test_fonte_que_cai_segura_posicao_fresca_e_some_quando_envelhece():
    store = BusStore()
    client, _ = _client(_sppo_ok(["A1"]), _brt_ok(["901008"]))
    _poll(store, client)
    store._fleets["onibus"]["VELHO"] = Bus(id="VELHO", linha="100", lat=-22.9, lon=-43.2, vel=0,
                                           ts=int(time.time()) - 3600)
    client, _ = _client(_down, _brt_ok(["901008"]))
    _poll(store, client)
    assert ("onibus", "A1") in _modos(store)  # ainda fresco: fica, sem piscar
    assert ("onibus", "VELHO") not in _modos(store)  # passou de STALE_AFTER_S: sai


def test_as_duas_fora_do_ar_levanta_e_congela_snapshot():
    store = BusStore()
    client, _ = _client(_sppo_ok(["A1"]), _brt_ok(["901008"]))
    _poll(store, client)
    client, _ = _client(_down, _down)
    with pytest.raises(RuntimeError):
        _poll(store, client)
    assert _modos(store) == [("brt", "901008"), ("onibus", "A1")]
