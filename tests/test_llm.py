"""The model provider layer (ported from mdo-niger-assistant): configuration, the OpenAI-compatible path against a fake
HTTP server (tool call round trip, malformed tool call, timeout, errors), the explicit tool loop with any provider, and
the agreement's check of the provider when real data are used. No network, no model."""
import hashlib
import json
import shutil

import app as webapp
import httpx
import pytest
from webutil import store

from ituri_agent import accord, llm, tools
from ituri_agent.agent import SYSTEM, IturiAgent
from ituri_agent.moteur_skill import REPO, moteur

LOCAL = "http://127.0.0.1:11434/v1"


def settings(**change):
    env = {"ITURI_AGENT_PROVIDER": "openai_compatible", "ITURI_AGENT_MODEL": "local-model", "ITURI_AGENT_BASE_URL": LOCAL} | change
    return llm.settings_from_env(180, env)


# ---- Configuration ------------------------------------------------------------------------------------------------

def test_the_default_is_anthropic():
    s = llm.settings_from_env(180, {})
    assert (s.provider, s.model, s.base_url, s.api_key_env, s.timeout, s.effort) == ("anthropic", "claude-opus-5-5", "", "ANTHROPIC_API_KEY", 180, "high")
    assert isinstance(llm.make(s, client=object()), llm.AnthropicProvider)


@pytest.mark.parametrize(("env", "why"), [
    ({"ITURI_AGENT_PROVIDER": "other"}, "anthropic ou openai_compatible"),
    ({"ITURI_AGENT_PROVIDER": "openai_compatible", "ITURI_AGENT_BASE_URL": LOCAL}, "ITURI_AGENT_MODEL"),
    ({"ITURI_AGENT_PROVIDER": "openai_compatible", "ITURI_AGENT_MODEL": "m"}, "ITURI_AGENT_BASE_URL"),
    ({"ITURI_AGENT_TIMEOUT": "bientôt"}, "nombre de secondes"),
])
def test_a_wrong_configuration_says_what_to_set(env, why):
    with pytest.raises(llm.ProviderError, match=why):
        llm.settings_from_env(180, env)


def test_an_openai_compatible_provider_is_configured_by_environment():
    s = settings(ITURI_AGENT_TIMEOUT="30")
    assert (s.provider, s.model, s.base_url, s.api_key_env, s.timeout) == ("openai_compatible", "local-model", LOCAL, "", 30.0)
    assert llm.host(s.base_url) == "127.0.0.1"


# ---- The OpenAI-compatible path, against a fake server ------------------------------------------------------------

def completion(message, finish, prompt=100, completion_tokens=20, cached=0):
    return {"id": "c1", "object": "chat.completion", "model": "local-model",
            "choices": [{"index": 0, "message": {"role": "assistant", **message}, "finish_reason": finish}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion_tokens, "prompt_tokens_details": {"cached_tokens": cached}}}


def tool_call(name, arguments, cid="call_1"):
    return {"role": "assistant", "content": None, "tool_calls": [{"id": cid, "type": "function", "function": {"name": name, "arguments": arguments}}]}


def fake_server(replies, seen, **env):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append({"url": str(request.url), "headers": dict(request.headers), "body": json.loads(request.content)})
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, httpx.Response):
            return reply
        return httpx.Response(200, json=reply)
    return llm.OpenAICompatibleProvider(settings(**env), http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_a_tool_call_round_trip_through_the_agent():
    seen = []
    provider = fake_server([completion(tool_call("classement", json.dumps({"maladie": "IRA", "top": 3})), "tool_calls", cached=40),
                            completion({"content": "Voir le tableau."}, "stop")], seen)
    a = IturiAgent(provider=provider).ask("Zones les plus touchées par les IRA ?")

    assert a.text == "Voir le tableau." and [c["tool"] for c in a.tool_calls] == ["classement"]
    assert a.input_tokens == 200 and a.output_tokens == 40 and a.cache_read_tokens == 40
    first, second = seen[0]["body"], seen[1]["body"]
    assert seen[0]["url"] == f"{LOCAL}/chat/completions" and first["model"] == "local-model" and "authorization" not in seen[0]["headers"]
    assert first["messages"][0] == {"role": "system", "content": SYSTEM}
    assert first["messages"][-1] == {"role": "user", "content": "Zones les plus touchées par les IRA ?"}
    assert {t["function"]["name"] for t in first["tools"]} == {t.name for t in tools.TOOLS} and first["tools"][0]["type"] == "function"
    assistant, result = second["messages"][-2], second["messages"][-1]
    assert assistant["tool_calls"][0]["id"] == "call_1"
    assert result["role"] == "tool" and result["tool_call_id"] == "call_1" and json.loads(result["content"])["outil"] == "classement"
    assert a.published and a.caveats  # the table and the cautions reach the reader whatever the provider
    assert a.provenance["modele"] == "local-model" and a.provenance["fournisseur"] == "openai_compatible"


def test_a_malformed_tool_call_goes_back_to_the_model():
    seen = []
    provider = fake_server([completion(tool_call("serie", "{maladie: IRA"), "tool_calls"),
                            completion(tool_call("situation", json.dumps(["pas", "un", "objet"]), "call_2"), "tool_calls"),
                            completion(tool_call("pas_un_outil", "{}", "call_3"), "tool_calls"),
                            completion({"content": "Je n'ai pas pu lire le tableau."}, "stop")], seen)
    a = IturiAgent(provider=provider).ask("IRA ?")
    assert a.text == "Je n'ai pas pu lire le tableau." and a.tool_calls == []
    errors = [s["body"]["messages"][-1]["content"] for s in seen[1:]]
    assert "pas un objet JSON" in errors[0] and "pas un objet JSON" in errors[1] and "Outil inconnu 'pas_un_outil'" in errors[2]


def test_a_server_that_does_not_answer_in_time():
    provider = fake_server([httpx.ReadTimeout("lent")], [], ITURI_AGENT_TIMEOUT="5")
    with pytest.raises(llm.ProviderError, match="n'a pas répondu en 5 secondes") as e:
        IturiAgent(provider=provider).ask("q")
    assert "n'a pas répondu" in webapp.friendly_error(e.value)


@pytest.mark.parametrize(("reply", "why"), [(httpx.Response(500, text="model not loaded"), "a répondu 500"),
                                            (httpx.Response(200, json={"oops": 1}), "pas une chat completion"),
                                            (httpx.ConnectError("refused"), "injoignable")])
def test_server_errors_say_what_happened(reply, why):
    with pytest.raises(llm.ProviderError, match=why):
        IturiAgent(provider=fake_server([reply], [])).ask("q")


def test_a_key_is_sent_only_when_configured(monkeypatch):
    monkeypatch.setenv("LOCAL_MODEL_KEY", "secret-test-value")
    seen = []
    fake_server([completion({"content": "ok"}, "stop")], seen, ITURI_AGENT_API_KEY_ENV="LOCAL_MODEL_KEY").complete("s", [], [], 10)
    assert seen[0]["headers"]["authorization"] == "Bearer secret-test-value"
    monkeypatch.delenv("LOCAL_MODEL_KEY")
    with pytest.raises(llm.ProviderError, match="LOCAL_MODEL_KEY est vide"):
        fake_server([], [], ITURI_AGENT_API_KEY_ENV="LOCAL_MODEL_KEY")


def test_stop_reasons_are_normalized():
    p = fake_server([completion({"content": "coupé"}, "length"), completion({"content": "non"}, "content_filter"),
                     completion(tool_call("catalogue", "{}"), "stop")], [])
    assert [p.complete("s", [], [], 10).stop_reason for _ in range(3)] == ["max_tokens", "refusal", "tool_use"]


# ---- The loop is the same for every provider ----------------------------------------------------------------------

class Scripted:
    """A provider in a few lines: what the agent needs from one."""
    name, model, base_url = "test", "m", ""

    def __init__(self, replies):
        self.replies, self.sent = replies, []

    def complete(self, system, messages, tools_, max_tokens):
        self.sent.append(list(messages))
        return self.replies.pop(0)

    def assistant_turn(self, reply):
        return [{"role": "assistant", "content": reply.text}]

    def tool_results(self, results):
        return [{"role": "tool", "content": out, "error": err} for _, out, err in results]


def test_a_paused_turn_is_sent_back_without_running_tools():
    p = Scripted([llm.Reply("", [], "pause_turn"), llm.Reply("Fait.", [], "end_turn")])
    a = IturiAgent(provider=p).ask("q")
    assert a.text == "Fait." and p.sent[1][-1] == {"role": "assistant", "content": ""} and a.tool_calls == []


def test_a_cut_answer_and_a_time_out_are_said(monkeypatch):
    assert "coupée" in IturiAgent(provider=Scripted([llm.Reply("Partiel", [], "max_tokens")])).ask("q").text
    monkeypatch.setitem(tools.LIMITS, "seconds_per_question", -1)
    p = Scripted([llm.Reply("", [llm.ToolCall("1", "catalogue", {})], "tool_use")])
    a = IturiAgent(provider=p).ask("q")
    assert "limite prévue" in a.text and a.tool_calls == [], "the tools of a reply that comes too late do not run"


def test_a_tool_with_arguments_of_the_wrong_type_returns_an_error_to_the_model():
    p = Scripted([llm.Reply("", [llm.ToolCall("1", "serie", {"maladie": "IRA", "de": "début"})], "tool_use"), llm.Reply("ok", [], "end_turn")])
    IturiAgent(provider=p).ask("q")
    result = p.sent[1][-1]
    assert result["error"] is True and result["content"].startswith("Erreur")


# ---- The agreement allows the provider -----------------------------------------------------------------------------

def agreement_file(tmp_path, **change):
    copy = tmp_path / "signe.pdf"
    copy.write_bytes(b"signe")
    a = {"accorde_par": "Propriétaire inventé", "reference": "A-1", "empreinte_document_signe": hashlib.sha256(b"signe").hexdigest(),
         "chemin_document_signe": str(copy), "date_accord": "2026-01-01", "echeance": "2099-12-31", "personnes_autorisees": ["analyste"],
         "couvre_envoi_a_anthropic_avec_abonnement": True, "reglage_entrainement_desactive": True, "exclusions": ""} | change
    path = tmp_path / "accord.local.json"
    path.write_text(json.dumps(a), encoding="utf-8")
    return a, path


@pytest.mark.parametrize(("allowed", "hosts", "provider", "url", "ok"), [
    (None, [], "anthropic", "", True),  # an agreement without the list covers Anthropic only
    (None, [], "openai_compatible", LOCAL, False),
    (["anthropic"], [], "anthropic", "https://api.anthropic.com", True),
    (["anthropic"], [], "anthropic", "https://proxy.example.org", False),
    (["local"], [], "anthropic", "", False),
    (["local"], [], "openai_compatible", LOCAL, True),
    (["local"], [], "openai_compatible", "http://localhost:8080/v1", True),
    (["local"], [], "openai_compatible", "http://gpu-server.lan:8000/v1", False),
    (["local"], ["gpu-server.lan"], "openai_compatible", "http://gpu-server.lan:8000/v1", True),
    (["anthropic", "local"], [], "openai_compatible", "https://api.example.com/v1", False),
    ("anthropic", [], "anthropic", "", False),
])
def test_the_agreement_names_the_providers_allowed(tmp_path, allowed, hosts, provider, url, ok):
    change = {"local_model_hosts": hosts} | ({} if allowed is None else {"allowed_model_providers": allowed})
    a, _ = agreement_file(tmp_path, **change)
    if ok:
        accord.verifier_fournisseur(a, provider, url)
    else:
        with pytest.raises(moteur.Erreur, match="Refus"):
            accord.verifier_fournisseur(a, provider, url)


def test_the_example_lists_the_providers():
    example = json.loads((REPO / "accord.local.example.json").read_text(encoding="utf-8"))
    assert example["allowed_model_providers"] == ["anthropic"] and example["local_model_hosts"] == []


def real_copy(tmp_path, monkeypatch):
    """A copy of the invented export marked as real, used through ITURI_DONNEES."""
    data = tmp_path / "reelles"
    shutil.copytree(moteur.dossier_donnees(), data)
    catalogue = json.loads((data / "catalogue.json").read_text(encoding="utf-8"))
    (data / "catalogue.json").write_text(json.dumps({**catalogue, "synthetique": False}), encoding="utf-8")
    monkeypatch.setenv("ITURI_DONNEES", str(data))
    return data


def test_real_data_are_refused_without_a_valid_agreement(tmp_path, monkeypatch):
    real_copy(tmp_path, monkeypatch)
    with pytest.raises(moteur.Erreur, match="Refus : données réelles sans accord valide"):
        IturiAgent(provider=Scripted([]))
    out = json.loads(tools.catalogue.call({}))
    assert out["ok"] is False and "sans accord valide" in out["erreur"], "the tools refuse too, through the engine"
    with pytest.raises(SystemExit, match="sans accord valide"):
        webapp.check_startup(store(tmp_path / "state"))
    # An expired agreement is refused the same way.
    _, path = agreement_file(tmp_path, echeance="2026-01-02")
    monkeypatch.setenv("ITURI_ACCORD", str(path))
    with pytest.raises(moteur.Erreur, match="expiré"):
        IturiAgent(provider=Scripted([]))


def test_real_data_refuse_a_provider_the_agreement_does_not_allow(tmp_path, monkeypatch):
    real_copy(tmp_path, monkeypatch)
    _, path = agreement_file(tmp_path, allowed_model_providers=["anthropic"])
    monkeypatch.setenv("ITURI_ACCORD", str(path))
    with pytest.raises(moteur.Erreur, match="modèle local"):
        IturiAgent(provider=fake_server([], []))
    acc = store(tmp_path / "state")
    for key, value in {"ITURI_AGENT_PROVIDER": "openai_compatible", "ITURI_AGENT_MODEL": "m", "ITURI_AGENT_BASE_URL": LOCAL}.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(SystemExit, match="modèle local"):
        webapp.check_startup(acc)
    monkeypatch.delenv("ITURI_AGENT_PROVIDER")
    with pytest.raises(SystemExit, match="ne nomme pas"):  # Anthropic requests sent elsewhere
        webapp.check_startup(acc)
    monkeypatch.delenv("ITURI_AGENT_BASE_URL")
    webapp.check_startup(acc)  # Anthropic is allowed
    p = Scripted([llm.Reply("", [llm.ToolCall("1", "catalogue", {})], "tool_use"), llm.Reply("Données réelles : voir.", [], "end_turn")])
    p.name = "anthropic"
    assert IturiAgent(provider=p).ask("q").provenance["donnees"] == "reelles"
    assert tools.banner({"synthetique": False}) in tools.CAVEATS


def test_synthetic_data_never_need_an_agreement():
    accord.exiger_fournisseur(tools.ouvrir(), "openai_compatible", "https://anywhere.example.com/v1")
