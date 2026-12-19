import httpx

# A API antiga (dados.mobilidade.rio/gps/sppo) foi deprecada em 2026-10 e desligada até
# 30/11/2026 (responde 404 "no Route matched"). Substituta oficial: a API centralizada ITS,
# com os mesmos nomes de campo (id_veiculo, servico, latitude, ...). Ver docs/api-notes.md.
SPPO_URL = "https://its.mobilidade.rio/v1/geolocalizacao/veiculos"
# Feed público do BRT (outro host, outro backend: se a ITS cair, o BRT segue). Também deprecado
# pela prefeitura, mas no ar em 2026-12-19. Se sumir, trocar por ITS `modo=brt` (mesmo dado).
BRT_URL = "https://dados.mobilidade.rio/gps/brt"
# ~10k linhas/min hoje = 2 páginas de 5000. Teto contra cursor em loop.
MAX_PAGES = 10


async def fetch_sppo(client: httpx.AsyncClient) -> list[dict]:
    """Posições do minuto UTC corrente, todas as páginas. A ITS só guarda o minuto que está
    correndo (minutos passados somem do cache em segundos), então não há janela pra pedir:
    o store mescla por id_veiculo entre polls. Levanta em erro de rede/HTTP."""
    params: dict = {"sistema": "sppo", "limit": 5000}
    rows: list[dict] = []
    for _ in range(MAX_PAGES):
        resp = await client.get(SPPO_URL, params=params, timeout=15)
        resp.raise_for_status()
        body = resp.json()
        rows += body["data"]
        if not body.get("next_cursor"):
            break
        params["cursor"] = body["next_cursor"]
    return rows


async def fetch_brt(client: httpx.AsyncClient) -> list[dict]:
    resp = await client.get(BRT_URL, timeout=15)
    resp.raise_for_status()
    return resp.json()["veiculos"]
