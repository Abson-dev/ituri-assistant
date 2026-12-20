"""Web app of the Ituri assistant: a chat in the browser over the read-only tools of ituri_agent, with individual
accounts. Built on the model of wfp-chad-data-assistant's web app, in French.

From the repository root:
  python manage_users.py add you@example.org --name "Your Name" --admin     # the first account
  python web/app.py

Every page but the sign-in needs an account, created by the administrator (manage_users.py). The chats, the daily
counts, the feedback and the security log are kept per account in ITURI_AGENT_STATE (see web/accounts.py), never in
the repository. It answers with ANTHROPIC_API_KEY (or another provider, see ITURI_AGENT_PROVIDER in README.md); the
fixed example and the help pages work without it. Real data are used only with a valid agreement that allows the
model provider. It listens on 127.0.0.1 unless HOST says otherwise; put HTTPS in front of a server that others reach.
"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

AGENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AGENT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from accounts import AccountError, Accounts, default_state, model_question  # noqa: E402

from ituri_agent import __version__, accord, llm, tools  # noqa: E402
from ituri_agent.moteur_skill import moteur  # noqa: E402

STATIC = Path(__file__).with_name("static")
# Accounts, chats, daily counts, feedback and the security log stay on this computer, never in the repository.
STATE = default_state()
COOKIE = "ituri_agent_session"
CSP = "; ".join(["default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'", "img-src 'self' data:",
                 "font-src 'self'", "connect-src 'self'", "object-src 'none'", "base-uri 'none'", "frame-ancestors 'none'",
                 "form-action 'self'"])
NO_EXPORT = "Export introuvable : lancer export/exporter.R (export synthétique du pipeline) ou python demo/creer_demo.py (démo inventée)."


class Context(BaseModel):
    # The code of a place picked with "@" in the question box; checked against the export's places, dropped if unknown.
    place: str = ""


class Chat(BaseModel):
    question: str
    chat_id: str | None = None
    context: Context | None = None


class Login(BaseModel):
    email: str
    password: str


class NewPassword(BaseModel):
    current: str
    new: str


class Feedback(BaseModel):
    chat_id: str
    turn: int
    rating: Literal["up", "down"]
    comment: str = ""


def open_accounts(state: Path | None = None) -> Accounts:
    return Accounts((state or STATE) / "accounts.sqlite", tools.LIMITS)


def check_startup(accounts: Accounts) -> None:
    """The app never runs without an account to sign in with, nor on real data without a valid agreement that allows
    the configured model provider. Without an export it starts, and says so."""
    try:
        settings = llm.settings_from_env(tools.LIMITS["seconds_per_question"])
        if tools.export_present():
            accord.exiger_fournisseur(tools.ouvrir(), settings.provider, settings.base_url)
    except (moteur.Erreur, llm.ProviderError) as e:
        raise SystemExit(str(e)) from None
    if accounts.count_active() == 0:
        raise SystemExit('Aucun compte. Créez le premier : python manage_users.py add vous@example.org --name "Votre nom" --admin')


def first_sentence(doc: str) -> str:
    """The first sentence of a tool's description, for the "Zones et données" page."""
    text = " ".join(doc.split())
    return text.split(". ")[0].rstrip(".") + "."


def has_api_key() -> bool:
    """The key the configured provider needs is set (a local server may need none)."""
    try:
        key_env = llm.settings_from_env(tools.LIMITS["seconds_per_question"]).api_key_env
    except llm.ProviderError:
        return False
    return not key_env or bool(os.environ.get(key_env))


def default_agent_factory():
    from ituri_agent.agent import IturiAgent
    return IturiAgent()


def create_app(accounts: Accounts | None = None, agent_factory: Callable = default_agent_factory, state: Path | None = None) -> FastAPI:
    app = FastAPI(title="Assistant de surveillance de l'Ituri", docs_url=None, redoc_url=None, openapi_url=None)
    state = state or STATE
    accounts = accounts or open_accounts(state)
    feedback_lock = threading.Lock()
    busy = threading.Semaphore(tools.LIMITS["concurrent_questions"])
    attempts: dict[str, list[float]] = {}
    secure_cookie = os.environ.get("ITURI_AGENT_SECURE_COOKIE", "").lower() == "true"

    def ip_of(request: Request) -> str:
        return request.client.host if request.client else "?"

    def user_of(request: Request, allow_must_change: bool = False) -> dict:
        """The signed-in person, or 401; 403 while a temporary password is not yet changed."""
        u = accounts.session_user(request.cookies.get(COOKIE, ""))
        if u is None:
            raise HTTPException(401, "Connectez-vous d'abord.")
        if u["must_change"] and not allow_must_change:
            raise HTTPException(403, "Changez d'abord votre mot de passe temporaire.")
        return u

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/favicon.ico")
    def favicon():
        return FileResponse(STATIC / "logo.svg", media_type="image/svg+xml")

    @app.get("/api/health")
    def health():
        return {"ok": True}

    # ---- Sign-in -------------------------------------------------------------------------------------------

    @app.post("/api/login")
    def login(body: Login, request: Request):
        ip, now = ip_of(request), time.time()
        for known in [k for k, v in attempts.items() if not v or now - v[-1] >= 60]:
            del attempts[known]
        recent = [t for t in attempts.get(ip, []) if now - t < 60]
        if len(recent) >= tools.LIMITS["login_attempts_per_minute"]:
            raise HTTPException(429, "Trop de tentatives : attendez une minute.")
        attempts[ip] = recent + [now]
        try:
            token, user = accounts.login(body.email, body.password, ip)
        except AccountError as e:
            raise HTTPException(401, str(e)) from None
        hours = tools.LIMITS["session_hours"]
        response = JSONResponse({"ok": True, "user": user})
        response.set_cookie(COOKIE, token, max_age=hours * 3600, httponly=True, samesite="strict",
                            secure=secure_cookie or request.url.scheme == "https")
        return response

    @app.post("/api/logout")
    def logout(request: Request):
        accounts.logout(request.cookies.get(COOKIE, ""))
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE)
        return response

    @app.post("/api/password")
    def password(body: NewPassword, request: Request):
        u = user_of(request, allow_must_change=True)
        try:
            accounts.change_password(u, request.cookies.get(COOKIE, ""), body.current, body.new)
        except AccountError as e:
            raise HTTPException(400, str(e)) from None
        return {"ok": True}

    @app.get("/api/status")
    def status(request: Request):
        u = accounts.session_user(request.cookies.get(COOKIE, ""))
        if u is None:
            return {"locked": True}
        if u["must_change"]:
            return {"locked": False, "user": u}
        return {"locked": False, "user": u, "has_api_key": has_api_key(), "data": tools.build_info(), "no_export": NO_EXPORT,
                "tools": [t.name for t in tools.TOOLS], "limits": tools.LIMITS, "usage": accounts.usage(u)}

    @app.get("/api/places")
    def places(request: Request):
        """The places the question box offers after "@": the health zones of the export, code, name and level only."""
        user_of(request)
        return {"places": tools.places()}

    # ---- Help pages and the fixed example -------------------------------------------------------------------

    @app.get("/api/about")
    def about(request: Request):
        """What the "Comment ça marche" and "Zones et données" pages show: the export, its zones, diseases and weeks,
        the tools, what is masked and the limits."""
        user_of(request)
        described = [{"name": t.name, "does": first_sentence(t.description or "")} for t in tools.TOOLS]
        return {"data": tools.build_info(), "catalogue": tools.about_data(), "no_export": NO_EXPORT, "tools": described,
                "limits": tools.LIMITS, "masking": {"threshold": moteur.lire_limites()["seuil_deces"], "rule_version": moteur.VERSION_REGLE_MASQUAGE},
                "agent": {"version": __version__, "commit": moteur.commit_assistant()}}

    @app.post("/api/example")
    def example(request: Request):
        """A fixed answer written by the server from the export (no model, no API key, no cost), kept as a new chat."""
        u = user_of(request)
        if not busy.acquire(blocking=False):
            raise HTTPException(429, "Une autre question est en cours. Réessayez dans un instant.")
        try:
            if not tools.export_present():
                raise HTTPException(503, NO_EXPORT)
            from ituri_agent import exemple
            turn = json.loads(json.dumps(exemple.build(), ensure_ascii=False, default=str))
        except moteur.Erreur as e:
            raise HTTPException(503, str(e)) from None
        finally:
            busy.release()
        turn["at"] = datetime.now(UTC).isoformat(timespec="seconds")
        return {"chat_id": accounts.add_turn(u, None, turn), "turn": turn}

    # ---- Chats -----------------------------------------------------------------------------------------------

    @app.get("/api/chats")
    def chats(request: Request):
        return accounts.chats(user_of(request))

    @app.get("/api/chats/{chat_id}")
    def chat_get(chat_id: str, request: Request):
        c = accounts.chat(user_of(request), chat_id)
        if c is None:
            raise HTTPException(404, "Conversation introuvable.")
        return {"id": c["id"], "title": c["title"], "turns": c["turns"]}

    @app.delete("/api/chats/{chat_id}")
    def chat_delete(chat_id: str, request: Request):
        if not accounts.delete_chat(user_of(request), chat_id):
            raise HTTPException(404, "Conversation introuvable.")
        return {"ok": True}

    @app.post("/api/feedback")
    def feedback(body: Feedback, request: Request):
        """An opinion on one answer of the person's own chat, kept on this computer to find weak answers."""
        u = user_of(request)
        if len(body.comment) > tools.LIMITS["feedback_comment_chars"]:
            raise HTTPException(400, f"Le commentaire doit faire moins de {tools.LIMITS['feedback_comment_chars']} caractères.")
        try:
            turn = accounts.set_feedback(u, body.chat_id, body.turn, body.rating)
        except AccountError as e:
            raise HTTPException(404, str(e)) from None
        row = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "user": u["email"], "rating": body.rating, "comment": body.comment,
               "question": turn.get("question"), "answer": turn.get("text"), "example": bool(turn.get("example")),
               "tool_calls": turn.get("tool_calls"), "verification": turn.get("verification"), "caveats": turn.get("caveats"),
               "provenance": turn.get("provenance"), "documents": turn.get("documents")}
        with feedback_lock:
            state.mkdir(parents=True, exist_ok=True)
            with open(state / "feedback.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        return {"ok": True}

    @app.post("/api/chat/stream")
    def chat(body: Chat, request: Request):
        u = user_of(request)
        question = body.question.strip()
        if not question or len(question) > tools.LIMITS["max_question_chars"]:
            raise HTTPException(400, f"Posez une question de 1 à {tools.LIMITS['max_question_chars']} caractères.")
        if body.chat_id and accounts.chat(u, body.chat_id) is None:
            raise HTTPException(404, "Conversation introuvable.")
        if not busy.acquire(blocking=False):
            raise HTTPException(429, "Une autre question est en cours. Réessayez dans un instant.")
        if refusal := accounts.take_question(u):
            busy.release()
            raise HTTPException(429, refusal + " L'exemple fixe reste disponible.")
        events: queue.Queue = queue.Queue()
        # A place picked with "@" counts only if the export knows its code: anything else is dropped, never echoed.
        wanted = body.context.place.strip() if body.context else ""
        place = next((p for p in tools.places() if p["code"] == wanted), None) if wanted else None

        def work():
            turn = {"question": question, "at": datetime.now(UTC).isoformat(timespec="seconds")}
            if place:
                turn["place"] = place
            try:
                agent = agent_factory()
                # The history comes from the server's copy of the chat, not from the browser.
                agent.history = accounts.history(u, body.chat_id)
                a = agent.ask(model_question(turn), on_event=events.put)
                turn.update(text=a.text, published=a.published, tool_calls=a.tool_calls, input_tokens=a.input_tokens,
                            output_tokens=a.output_tokens, refused=a.refused, verification=a.verification, provenance=a.provenance,
                            tool_outputs=a.tool_outputs, caveats=a.caveats, documents=a.documents, followups=a.followups)
                turn = json.loads(json.dumps(turn, ensure_ascii=False, default=str))
                chat_id = accounts.add_turn(u, body.chat_id, turn)
                events.put({"type": "answer", "chat_id": chat_id, **turn})
            except Exception as e:  # shown to the user, without internals
                turn["error"] = friendly_error(e)
                chat_id = accounts.add_turn(u, body.chat_id, turn)
                events.put({"type": "error", "chat_id": chat_id, "message": turn["error"]})
            finally:
                busy.release()
                events.put(None)

        threading.Thread(target=work, daemon=True).start()

        def stream():
            while (event := events.get()) is not None:
                yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def friendly_error(e: Exception) -> str:
    name = type(e).__name__
    if isinstance(e, llm.ProviderError | moteur.Erreur):
        return str(e)
    if name == "AuthenticationError" or "authentication" in str(e).lower():
        return "La clé de l'API Anthropic manque ou n'est pas valide. Définir ANTHROPIC_API_KEY et redémarrer."
    if "credit balance" in str(e).lower():
        return "Le compte Anthropic n'a plus de crédits. L'administrateur doit en ajouter (console.anthropic.com), puis reposer la question."
    if name == "RateLimitError":
        return "La limite de requêtes de l'API est atteinte. Réessayez dans une minute."
    if name in ("APIConnectionError", "APITimeoutError"):
        return "L'API Anthropic est injoignable. Vérifiez la connexion et réessayez."
    return f"La question a échoué ({name}). Réessayez ou précisez-la."


if __name__ == "__main__":
    import uvicorn

    store = open_accounts()
    check_startup(store)
    uvicorn.run(create_app(store), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8030")))
