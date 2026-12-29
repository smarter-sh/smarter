"""
The LLM's media: the images that it draws or changes, the texts that it reads aloud, and the speech that it hears.

The LLM makes images and recordings with built-in tools. The speech is what a person says into Smarter Chat's
microphone, which is transcribed to text.

- :mod:`~smarter.apps.backoffice.llmtool.media.toolkit`: the tools that the harness offers, and their answers.
- :mod:`~smarter.apps.backoffice.llmtool.media.calls`: the calls to the Provider that make each file.
- :mod:`~smarter.apps.backoffice.llmtool.media.files`: where the files are kept, their links, and the images to change.
- :mod:`~smarter.apps.backoffice.llmtool.media.providers`: the Provider that makes them, and its client.
- :mod:`~smarter.apps.backoffice.llmtool.media.charges`: the journal entry and the ``media`` charge of each call.
- :mod:`~smarter.apps.backoffice.llmtool.media.transcription`: a recording from the chat's microphone, as text.

An LLMClient's ``spec.config.media`` sets them up, and chooses each one's Provider, model and settings
(:mod:`smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.media`).
"""
