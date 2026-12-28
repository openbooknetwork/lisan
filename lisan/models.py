"""The chat models a draft can run on, and which model writes which language.

A new model is one entry of MODELS. A new language for a model is one line of ROUTES, by the owner's word.

The translation models of Workers AI (m2m100, indictrans) are not here: they follow no names file and no
writing rule, and putting a link back into their answer means choosing the word that carries it, which code
may not do."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Model:
    alias: str
    id: str
    # The most characters of English in one call.
    chunk: int
    # Neurons for a million tokens, (input, output), or None where the catalogue gives no price. They are from
    # the account's model catalogue at $0.011 for 1,000 neurons, read on 24 December 2026.
    neurons: tuple | None
    note: str
    # Sent with the request as it stands. A model that reasons before it answers is told here not to: the
    # reasoning is paid for as output and can outlast the call.
    params: dict = field(default_factory=dict)


_NO_THINKING = {"chat_template_kwargs": {"enable_thinking": False}}

MODELS = {model.alias: model for model in [
    Model("eurollm", "@cf/utter-project/eurollm-9b-it", 2500, None,
          "Built for the languages of Europe. NOT SERVED on 24 December 2026: listed with no price, every call "
          "fails with 4003."),
    Model("sea-lion", "@cf/aisingapore/gemma-sea-lion-v4-27b-it", 2500, (31909, 50455),
          "Built for the languages of South-East Asia: id, th, vi."),
    Model("glm-flash", "@cf/zai-org/glm-4.7-flash", 2500, (5500, 36364),
          "General model, strong in Chinese, at a low rate. Its reasoning is switched off here.", _NO_THINKING),
    Model("llama-70b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast", 2500, (26636, 204818),
          "General model, follows long instructions well."),
    Model("gpt-oss-120b", "@cf/openai/gpt-oss-120b", 2500, (31818, 68182),
          "Largest general model of the list, with its reasoning set to low here.", {"reasoning_effort": "low"}),
    Model("mistral-small", "@cf/mistralai/mistral-small-3.1-24b-instruct", 2500, (31909, 50455),
          "General model with a strength in the languages of Europe."),
    Model("gemma-4", "@cf/google/gemma-4-26b-a4b-it", 2500, (9091, 27273),
          "Wide range of languages at a low rate. Its reasoning is switched off here.", _NO_THINKING),
    Model("llama-4-scout", "@cf/meta/llama-4-scout-17b-16e-instruct", 2500, (24545, 77273),
          "General model of many languages."),
]}

# A language with no line is written by no model. gemma-4 scored best in 13 of 21 languages on the matrix of
# 24 December 2026 and is the cheapest chat model; a line for another language waits for the owner's word.
# `ja` is here by the owner's word of 26 December 2026, for a first run of one story. The matrix's score method is
# weak for the Japanese script, so its figure for `ja` proves little: the agent's review of every text is the judge.
# `zh-CN` is here by the owner's word of 26 December 2026, for the stories of the First World War. The matrix put
# `glm-flash` first for it by 4 points of 100, which is inside the noise of one page, at 1.7 times the neurons.
# `ru` is here by the owner's word of 28 December 2026, for the stories of the First World War. The matrix put
# `llama-4-scout` first for it by 1 point of 100, which is inside the noise of one page, at 2.6 times the neurons.
ROUTES = {"tr": "gemma-4", "ja": "gemma-4", "zh-CN": "gemma-4", "ru": "gemma-4"}


class NoRoute(LookupError):
    pass


def resolve(name):
    """A model by its alias or by its full `@cf/...` id."""
    if name in MODELS:
        return MODELS[name]
    for model in MODELS.values():
        if model.id == name:
            return model
    raise LookupError(f'unknown model "{name}": `python -m lisan models` prints the aliases')


def route(lang):
    if lang not in ROUTES:
        raise NoRoute(f"no model is routed for {lang}")
    return resolve(ROUTES[lang])


def table():
    rows = [("alias", "model id", "chunk", "writes", "note")]
    for model in MODELS.values():
        writes = ", ".join(lang for lang, alias in ROUTES.items() if alias == model.alias)
        rows.append((model.alias, model.id, str(model.chunk), writes, model.note))
    width = [max(len(row[i]) for row in rows) for i in range(len(rows[0]) - 1)]
    return "\n".join("  ".join([*(cell.ljust(width[i]) for i, cell in enumerate(row[:-1])), row[-1]]) for row in rows)
