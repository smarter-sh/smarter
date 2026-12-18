---
name: smarter-writing
description: Use before writing or editing any prose that people will read - a blog post, release announcement, docs page, tutorial, course text, README or announcement - and whenever the user says that writing is bad, flat, choppy, pointless, padded or reads like a database. Sets the project's writing standard. Covers working out the reader before drafting, forming a good argument (a claim worth making, a chain of reasons, evidence, the strongest objection), making every fact serve it, an introduction that leads into the body, paragraphs that develop a point, stating facts affirmatively instead of opening with what isn't true, choosing which details deserve the page, when a conclusion is worth writing, and the revision passes and checker script to finish with.
---

# Smarter Writing

The standard is the prose of [Lawrence McDaniel's blog](https://blog.lawrencemcdaniel.com/), Wikipedia, The New York
Times, The Atlantic and The Economist. Smarter's articles should stand beside theirs in word choice, in clarity and in
the strength of their arguments.

Writing that falls short here nearly always has the same cause. The writer gathered facts, then wrote the facts down.
Good prose is written from an understanding of the facts. The steps below exist to put that understanding between the
research and the page.

## 1. Decide what you are saying before you draft

Write these four things in your scratchpad first. They take ten lines.

1. **The reader.** Who they are, and what they hope to find out.
2. **The argument.** The claim that the article makes, in one sentence. A topic ("MCP security") is a label and can't hold
   an article together. The next section covers how to find a claim and build a case for it.
3. **The points that prove it,** three to six of them, in an order where each one prepares the next.
4. **How much detail this reader wants.** An operator choosing a setting wants its consequence. A newcomer wants the
   idea and one example.

Then draft from those ten lines **with the research notes closed**. What you remember is usually what matters. Open the
notes again to check facts and to fetch the one figure or example that a point needs.

## 2. Form a good argument

An argument is a claim, the reasons to believe it, and the evidence for each reason. Work it out in your notes before
you write a sentence of the article, because good phrasing can't rescue an article that has nothing to assert.

**Find the claim.** Read through your research and ask what it adds up to. What surprised you? What would a smart reader
get wrong? What should they do differently once they know this? The answer to one of those is usually the thesis. Then
test it:

| Test                                       | Fails                                   | Passes                                                                                    |
| ------------------------------------------ | --------------------------------------- | ----------------------------------------------------------------------------------------- |
| Could a reasonable person doubt it?        | "Security is important."                | "Every defense fails someday, so security depends on what happens next."                  |
| Does it say something about the world?     | "Smarter has five layers of security."  | "Each layer has to assume that the one before it was beaten."                             |
| Would the reader act or think differently? | "We moved the pods to IAM roles."       | "What a stolen credential can do, where, and for how long decides how much a leak hurts." |
| Can you prove it with what you have?       | "This is the safest way to run an LLM." | "A fooled LLM can do only what its tools allow."                                          |

**Build the chain.** List the reasons that make the claim true, then put them in an order where each one raises the
question that the next one answers. Good orders include cause to effect, the attacker's next move, the reader's next
question, and the simple case before the hard one. Link the steps with "so", "because" or "but". Where only "and also"
fits, the step is in the wrong place or belongs to another article.

**Give each reason its best evidence.** One concrete example, a number that settles the matter, a mechanism explained, or
something that happened. Explain how the evidence proves the reason, since that is the step that writers skip and readers
need. A Smarter feature is evidence when it shows the principle at work. Present the problem and the principle first, and
the feature arrives as the answer.

**Meet the strongest objection.** Think of what a skeptical expert would say, and answer it where it would occur to them.
Admit the cases where the claim doesn't hold, such as the one threat in ten that a layer does nothing about. Readers
trust a writer who knows the limits of the case.

**Arrive somewhere.** By the last section the reader should hold a conclusion that they could explain to a colleague, and
could have reached for themselves from what you showed them.

**Two shapes to learn from.** The user names The Economist and The New York Times as models of argument. These are the
general forms of their opinion writing:

- **The Economist's editorial** opens on an event, says what it reveals, and states its judgment early and plainly. Each
  paragraph then gives one reason. It grants the other side its best point, shows why the judgment survives it, and ends
  with what should be done. Use it for an engineering opinion or a design decision.
- **The Times's essay** opens on something particular, such as a person, a moment or a question, and widens until the
  reader sees the general problem in it. The claim arrives once the reader has begun to suspect it, the evidence deepens
  it, and the ending returns to the opening with its meaning changed. Use it for a story or a lesson learned.

A how-to makes an argument too. Its claim is that this is a good way to do the job, and each step shows why it comes when
it does. A reference page is the exception. It exists to be looked up, and only its introduction needs a point.

State the finished argument in four or five sentences, each following from the last. If that summary would persuade a
colleague, write the article. If it reads like a table of contents, keep thinking.

## 3. Introduction, body, and a conclusion if it earns its place

**The introduction makes an argument that the body goes on to prove.** In two or three short paragraphs it names the
subject, shows what is at stake, and arrives at the claim. A reader should finish it knowing why the article exists and
wanting the next section. The user wrote this one, for the article on MCP security:

> Anthropic introduced MCP in November 2024, and less than 10 months later the first malicious MCP server was
> discovered. [...] MCP Servers are a target-rich, quickly evolving threat vector. That's why we've invested so much time
> and effort into securing them.

An event, its meaning, and the response, each sentence causing the next. By the end, a section on defenses is exactly
what the reader expects.

**The opening paragraph sets the stage.** Its last sentences tell the reader why the subject matters and what the article
will do about it. A few words make the difference, as in the user's correction to the same article:

> **States a fact and stops:** Both directions are open to attack.
>
> **Sets the stage:** Importantly, both directions are exposed to attack. This article examines in detail what Smarter
> does to keep both directions operating safely.

"Importantly" tells the reader how to weigh the fact, and the second sentence makes a promise that the rest of the article
keeps. One such sentence belongs in the opening. A section-by-section tour of what's coming is still padding.

**The body follows the introduction's argument in order.** Each section advances it by one step, and its opening sentence
grows out of the section before. Use the heading that a practitioner would search for ("Sandbox", "Rate limits").

**A conclusion is optional.** Write one when it gives the reader something new, such as a judgment, a consequence or a
next step. An article whose last section ends well is finished.

## 4. Paragraphs

A paragraph develops one point. Its first sentence makes the point, and the rest explain it, support it or say what
follows from it, joined by the words that show how ("because", "so", "which means", "even so", "thus", "therefore"). If its sentences could
be shuffled without harm, it is a list of facts and needs rewriting.

The user singled out this one, from the MCP security article, as well crafted. Match it.

> An LLM is an unusual thing to secure, because it reads its instructions and its data as one stream of text. A sentence
> hidden on a web page, or in the description of a tool, can steer it as surely as a request from the person it's working
> for, and it acts on what it reads with whatever access you've given it. Security engineers had a name for this long
> before LLMs came along, the confused deputy, a program that's tricked into misusing its own authority. Filters catch
> many of these attacks, but sooner or later somebody will write one that gets through. So we built Smarter on the
> assumption that every defense will someday fail, the LLM's own judgment included, and that security depends on what
> happens next.

It opens with a claim and gives the reason in the same sentence. A concrete picture shows what the claim means, and a term
from outside the subject gives it history. The paragraph then grants what filters can do, says why that isn't enough, and
lands on the thesis of the whole article. Every sentence needs the one before it, and no figure, setting or feature name
interrupts.

Vary the length of sentences. A short sentence lands hard after a long one. Six short ones in a row read like a
telegram, so combine those that belong to one thought. A paragraph of a single sentence should be rare, and deliberate.

## 5. Make every fact serve the argument

An article asserts something, and its facts are there to prove it. This matters more than any other rule here. A page of
true, well-phrased facts that lead nowhere is still a list, and the reader finishes it wondering what the point was.

Before a fact goes in, finish this sentence: "This matters to my argument because ...". Then make sure that the reader
can see the answer, either in the paragraph itself or from its place in the sequence. A fact that leaves the sentence
unfinished comes out, however interesting it is. Each section should leave the thesis stronger than it found it, and hand
the next section a question to answer.

> **Facts, side by side:** Traefik refuses requests for `/.env`. Smarter limits each caller's requests. The operations
> endpoint needs an API key.
>
> **Facts that build a case** (the thesis is that every defense fails someday, so each needs a successor): Edge rules
> turn away requests that look wrong. An attacker's next move is to send requests that look right, and a great many of
> them, so the second layer counts them. A patient attacker stays under the limit, which leaves the question of who is
> calling, and that is the third layer's job.

Both versions hold the same information. In the second, each fact is the reason for the next one, and the thesis is
proved by the time the reader reaches the end.

### State each one affirmatively

Open every paragraph, and every sentence, with what is true. Readers come to learn what a thing is and does. Telling
them first what it isn't, what it doesn't do or what somebody might wrongly suppose makes them wait for the sentence
they came for.

| Opens with the anti-fact                                                     | States the fact                                                     |
| ---------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| The first two layers don't much care who's calling. The third one does.      | The third layer establishes who is calling.                         |
| Guardrails aren't just for prompts. They also check tool results.            | Guardrails check prompts and tool results alike.                    |
| This isn't a toy. It's a production platform.                                | Students learn on the same platform that companies run.             |
| You can't delete a Secret while an LLMClient uses it.                        | Smarter keeps a Secret for as long as an LLMClient uses it.         |
| Not one of the pods holds an AWS access key anymore. They use roles instead. | Each pod borrows temporary credentials from a role that it assumes. |

The same habit hides in "not X but Y", "rather than X", "X isn't the problem, Y is", and the rhetorical setup that
raises a misconception in order to knock it down. Delete the first half and keep Y. Skip features that Smarter decided
against building, and problems that Smarter already handles without the reader.

A limit that the reader must plan around is a fact, so state it, and lead with what they can do.

## 6. Choose the details

Each fact on the page has to make the argument clearer or more convincing to this reader. Everything else is white
noise, however accurate and however long it took to find.

- **Say what the data means.** "Most of the time goes to pulling images" serves a reader better than the six timings
  behind it. Give the one number that persuades, rounded as you would say it aloud.
- **Choose one telling example** over a survey of all the cases.
- **Leave reference material in the reference.** Limits, timeouts, setting names, ports and versions belong in the
  docs. Link to them.
- **Leave out the project's own bookkeeping,** such as dates of changes, counts of files, commits and tests, and who
  fixed what. A table or figure can hold data that the reader will look things up in.

**Use a footnote for what some readers need and the argument doesn't.** It keeps the body moving for everyone, and still
serves the reader who came for that detail. Good candidates are a mapping to standards, a source or the method behind a
figure, a qualification that only a specialist would raise, and a short aside on terminology. The article on MCP security
argues that every defense someday fails. Its table of how Smarter lines up with ISO/IEC 27001, the EU AI Act and other
frameworks adds nothing to that argument, but a compliance officer will look for it, so it belongs in a footnote to the
sentence about auditors.

Test a footnote from both sides. The body must make complete sense to someone who never reads it, and at least one kind
of reader must be glad that it's there. Anything that the argument depends on, or that the reader must know to stay safe,
goes in the body. Trivia gets cut, since a footnote is no refuge for a fact that nobody needs. One to three in an article
is plenty.

> **Data:** mypy joined the hooks on November 9, 2026, and one change fixed 1,990 errors in 314 files.
>
> **Prose:** mypy reads the type hints and catches the call that passes a string where a number belongs, before anybody
> runs the code. In a codebase too large for one person to remember, that is the closest thing to a colleague who has
> read all of it.

## 7. Words

Write as an educated person speaks to another whom they respect. Prefer the exact word to the general one and the
ordinary word to the jargon, and let an uncommon word in when it is the right one. Use active verbs with a person or a
thing doing the work. Use "we" for the project and "you" for the reader. Explain a technical term where it first
appears, in a clause, and then use it freely.

Claim what you can support, at the strength that you can support it. "Potentially costs money" is honest where "costs
money" overstates. Take a position when the evidence supports one, since a careful opinion is worth more to a reader
than a neutral inventory.

Each of the model publications is strong at something worth borrowing:

| Source                   | What to borrow                                                                    |
| ------------------------ | --------------------------------------------------------------------------------- |
| Lawrence McDaniel's blog | The reader's own question, answered from experience: "Well, you can. And I have." |
| Wikipedia                | A first sentence that defines the subject, and even-handed precision              |
| The New York Times       | The most important thing first, and concrete nouns                                |
| The Atlantic             | An argument that builds across a long piece, and transitions that carry it        |
| The Economist            | Economy, dry confidence, and a paragraph that ends on its consequence             |

## 8. Revise

A first draft is raw material. Make these passes, rewriting as you go, before anyone sees it.

1. **The argument test.** Write the thesis at the top of a scratch page, and under it, for each paragraph, the few words
   that say how it supports the thesis. Rewrite or cut every paragraph whose line is blank, or says only what the
   paragraph is about.
2. **The outline test.** Read only the introduction and the first sentence of each paragraph. They should tell the whole
   argument, in order. Fix the structure before touching sentences.
3. **The deletion test.** For each sentence, ask what the reader would lose without it. Cut it if the answer is nothing.
4. **The fact-first test.** Run the checker, which lists openings that state what isn't true, paragraphs dense with
   numbers, runs of short sentences and one-sentence paragraphs. Rewrite each paragraph opening it reports. Judge the
   others in their place.

   ```console
   skills/smarter-writing/scripts/check-prose.py <post.md or post.html>
   ```

5. **The comparison test.** Read a page from a model source, then your introduction straight after. Wikipedia and Lawrence
   McDaniel's blog can be fetched. The New York Times and The Economist refuse automated readers, so work from any
   article that the user pastes in. If your introduction sounds like release notes beside the model, rewrite it from the
   argument rather than patching it.
6. **The reference test.** Check what every "it", "this" and "they" points to, and that every fact survived the rewriting.

The checker finds symptoms. A draft can pass it and still be dull, so the argument, outline, deletion and comparison tests matter most.

When the user corrects the writing, find the rule here that the passage broke and repair the whole piece for it, because
the same fault is usually elsewhere too. The user's own sentences stay exactly as they wrote them.
