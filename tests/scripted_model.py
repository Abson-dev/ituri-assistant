"""A stand-in for the Anthropic client: it replies with scripted tool calls, which the agent's own loop runs through its
real tools (and so through the engine), so the tests exercise the whole loop (tools, results, figure check,
publishing, streaming) with no API key. It says nothing about how the real model would choose. Ported from
mdo-niger-assistant."""
from types import SimpleNamespace as NS

REWRITE = "Le contrôle automatique de ta réponse"


def text(s):
    return NS(type="text", text=s)


def usage():
    return NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0)


class ScriptedClient:
    """script = a list of steps; a step is [(tool name, arguments), ...], one reply of the model; `answer` is the final
    text, or a list of texts for successive final replies (a rewrite asked by the figure check). Each new question
    starts the script again. calls holds the arguments of every request, as sent. A step's arguments may be a function
    of the tool results so far (a list of their texts), to use a resultat_id the engine computed."""

    def __init__(self, script, answer="Fait."):
        self.script, self.answer = script, answer
        self.calls = []
        self.step = 0
        self.finals = 0
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})
        last = kw["messages"][-1]["content"]
        if isinstance(last, str) and not last.startswith(REWRITE):  # a new question, not the request to rewrite an answer
            self.step, self.finals = 0, 0
        if self.step < len(self.script):
            outputs = [b["content"] for m in kw["messages"] if isinstance(m["content"], list) for b in m["content"]
                       if isinstance(b, dict) and b.get("type") == "tool_result"]
            calls = self.script[self.step]
            self.step += 1
            blocks = [NS(type="tool_use", id=f"t{self.step}_{i}", name=name, input=args(outputs) if callable(args) else args)
                      for i, (name, args) in enumerate(calls)]
            return NS(content=blocks, stop_reason="tool_use", usage=usage())
        answers = self.answer if isinstance(self.answer, list) else [self.answer]
        reply = answers[min(self.finals, len(answers) - 1)]
        self.finals += 1
        return NS(content=[text(reply)], stop_reason="end_turn", usage=usage())
