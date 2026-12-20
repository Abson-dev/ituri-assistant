"""The MCP server: the same tools as the web app's model, minus publish_result, the cautions after each result, and
real data refused without the agreement and a declared client provider. In process, on the demo export."""
import json

import anyio
from mcp import Client

import mcp_server
from ituri_agent import accord, tools


def session(work):
    async def go():
        async with Client(mcp_server.build_server()) as client:
            return await work(client)

    return anyio.run(go)


def test_lists_the_tools_read_only():
    listed = session(lambda c: c.list_tools()).tools
    assert {t.name for t in listed} == {t.name for t in tools.TOOLS} - {"publish_result"}
    for t in listed:
        assert t.input_schema["type"] == "object"
        assert t.annotations.read_only_hint and not t.annotations.destructive_hint


def test_result_carries_provenance_and_cautions():
    r = session(lambda c: c.call_tool("classement", {"maladie": "cholera", "top": 3}))
    text = r.content[0].text
    assert not r.is_error, text
    body, cautions = text.split("\n\nAvertissements pour le lecteur", 1)
    out = json.loads(body)
    assert out["ok"] and out["provenance"]["donnees"] == "synthetiques"
    assert tools.SYNTHETIC in cautions


def test_engine_refusal_and_unknown_tool_are_errors():
    r = session(lambda c: c.call_tool("serie", {"maladie": "pas une maladie"}))
    assert r.is_error and json.loads(r.content[0].text.split("\n\n")[0])["ok"] is False
    r = session(lambda c: c.call_tool("serie", {"nope": "1"}))
    assert r.is_error and "maladie" in r.content[0].text
    r = session(lambda c: c.call_tool("publish_result", {}))
    assert r.is_error and "Outil inconnu" in r.content[0].text


def test_rules_prompt():
    got = session(lambda c: c.get_prompt("ituri_regles"))
    assert "publish_result" in got.messages[0].content.text


class RealExport:
    catalogue = {"synthetique": False}


def test_real_data_need_agreement_and_declared_provider(monkeypatch):
    monkeypatch.setattr(tools, "donnees", lambda: RealExport())

    def no_agreement():
        raise mcp_server.moteur.Erreur("Refus : pas d'accord")

    monkeypatch.setattr(accord, "lire_accord", no_agreement)
    assert "pas d'accord" in mcp_server.client_refusal()

    monkeypatch.setattr(accord, "lire_accord", lambda: {"allowed_model_providers": ["local"]})
    monkeypatch.delenv(mcp_server.CLIENT_ENV, raising=False)
    assert mcp_server.CLIENT_ENV in mcp_server.client_refusal()
    monkeypatch.setenv(mcp_server.CLIENT_ENV, "anthropic")
    assert "ne permet pas le fournisseur anthropic" in mcp_server.client_refusal()
    monkeypatch.setenv(mcp_server.CLIENT_ENV, "local")
    assert mcp_server.client_refusal() == ""
