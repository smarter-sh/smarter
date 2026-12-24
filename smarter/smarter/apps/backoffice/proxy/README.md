# Proxy

Passthrough access to 3rd party LLM provider APIs, with API keys that Smarter
keeps as Secrets.

A Proxy forwards requests, as they are, to a provider's native API, e.g.
`https://api.openai.com/v1/`. Callers use the provider's own SDK, with the
Proxy's URL as its base URL and a Smarter API key in place of the provider's.
Smarter adds the provider's API key, from a Secret, so it never leaves Smarter.

```python
from openai import OpenAI

client = OpenAI(
    base_url="https://<smarter>/api/v1/proxy/openai/",
    api_key="<Smarter API key>",
)
client.chat.completions.create(
    model="gpt-6-luna",
    messages=[{"role": "user", "content": "Hi"}],
)
```

Key features:

- passthrough of any method, path, query string, body and headers, including
  streams
- the provider's API key is a Smarter Secret. The caller's Smarter API key is
  never forwarded
- Smarter API keys in any SDK's header: `Authorization: Bearer`, `x-api-key`
  (Anthropic), `x-goog-api-key` (Gemini) or `api-key` (Azure OpenAI)
- `allowedPaths`, to limit callers to e.g. the inference endpoints
- budget controls: a budget's resource lock refuses requests with 402
- Guardrails (`spec.guardrails`) on the caller's latest message and the
  provider's answer, streamed or not, for chat/completions, completions,
  responses, Anthropic's messages and Gemini's generateContent. A block is
  refused in the provider API's own error format
- token usage is read from responses, including streams, and charged to the
  Proxy, the caller and the caller's account
- built-in Proxies for the built-in Providers, which every account may use

## Layout

- `models/`: the `Proxy` Django ORM model, `ProxyGuardrails`, and the usage
  reports' models
- `manifest/`: the Proxy manifest's Pydantic models, and its CLI broker
- `services.py`: the passthrough, `resolve_proxy()` and `ProxyForwarder`
- `guardrails/`: where each provider API keeps its text (`formats.py`), and
  `ProxyGuardrailScreen` (`screen.py`), which runs the Proxy's guardrails on
  each request and answer
- `authentication.py`: callers' Smarter API keys, in any SDK's header
- `api/v1/`: the passthrough endpoint, `/api/v1/proxy/<name>/<path>`
- `api/web/`: the web console's list api, which the Prompt Passthrough page
  reads too, and the page's session api,
  `/api/web/proxy/passthrough/<name>/<path>`
- `views/`, `urls.py`: the web console's list and manifest pages, at `/proxy/`,
  and the Prompt Passthrough page, at `/proxy/passthrough/`

The example Proxy manifests, one for each built-in Provider, are in the `proxies/` folder of
https://github.com/smarter-sh/example-manifests, which `manage.py initialize_platform` applies.

See the documentation: `docs/source/smarter-resources/smarter-proxy.rst`.

## Tests

```console
python manage.py test smarter.apps.backoffice.proxy.tests
```

The tests never call a real provider: `ProxyTestBase` installs a fake provider
with `configure_transport()`, and the passthrough refuses to call a real one
from the unit tests.
