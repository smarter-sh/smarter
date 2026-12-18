---
name: blog.smarter.sh-blog-post
description: Use when asked to write, rewrite or edit a blog post, article, essay, follow-up, retrospective, lesson-learned or how-to for blog.smarter.sh that is not a release announcement, e.g. an explanation of a feature or a security design, an engineering opinion, or a story about how Smarter was built. Builds on smarter-writing, the project's prose standard, and adds what is specific to the blog - choosing between an explanatory article and a story, titles and openings, the author's voice, when to use figures, lists and takeaways, length, public-repo hygiene, and what to check before handing it over. For a post that announces a Smarter version, use blog.smarter.sh-release-announcement instead.
---

# blog.smarter.sh Blog Post

**Load `smarter-writing` first and follow its steps.** It sets the standard for the argument, the paragraphs and the
choice of detail. This skill adds what is particular to [blog.smarter.sh](https://blog.smarter.sh).

A post here explains one thing worth knowing to thousands of readers, most of whom have never seen Smarter's code. It
goes out under the name of Lawrence McDaniel, Smarter's creator.

## 1. Settle the brief

Write the ten-line brief from `smarter-writing` (reader, argument, points, level of detail) before anything else, and work
on the argument until its four- or five-sentence summary would persuade a colleague.

- **Choose the kind of post.** An **article** explains how something works today, why it matters and how to use it, in
  the present tense. It is the default. A **story** tells what happened and what it taught, and is written only when the
  user asks for a story, a retrospective or a lesson learned.
- **Write for everyone who will read it.** When one person's question prompted the post, generalize it, and leave out
  their industry and circumstances.
- **Treat the user's emphasis as a requirement.** A point they ask for gets a section of its own.
- **Keep to what the reader can act on or learn from.** Problems that Smarter solves by itself, incidents, bugs and how
  widely something is used inside Smarter belong to a story, if anywhere.
- **A sequel** links the earlier post in its first paragraph, recalls it in two sentences, and uses its terms.

For research in the repository (commits, history, code samples, links, productivity estimates), see
[references/evidence.md](references/evidence.md).

## 2. Title and opening

**The title** names the technology and says plainly what the reader gets, in title case, e.g. "Maintaining Code Quality
On A Large Python Django Project". Use words that a stranger to Smarter knows.

**The first sentence** names that technology and says something worth knowing about it. The rest of the introduction, in
one to three short paragraphs, builds to the argument.

> **Flat:** Smarter's production pods on Amazon EKS now get their AWS permissions from IAM Roles for Service Accounts
> (IRSA), and their Kubernetes permissions from a Kubernetes ServiceAccount. Not one of them holds an AWS access key
> anymore. [...] That sentence probably means a lot to some readers and very little to others. So this post explains the
> pieces from the ground up.
>
> **Argued:** An AWS access key works from any computer on the internet, for anyone who holds it, until somebody notices
> and revokes it. Every one of Smarter's production pods used to carry the same key, so a single leak would have exposed
> them all. IAM Roles for Service Accounts (IRSA) changes what there is to steal. Each pod now borrows credentials that
> expire within the hour, and a thief has to work quickly for very little.

Both say what changed. The second gives the reader a reason to care about it, and the sections on IAM, roles and tokens
now have a question to answer.

## 3. Body

- **Sections** are `##` headings in the order of the argument, named with the term that practitioners use. When a figure
  near the top shows the parts of something, the sections match it, part by part.
- **Prose carries the argument.** Use a list for steps or for parallel items that a reader will scan, and a table for
  values that they will look up or compare.
- **Draw what is mostly jargon.** When a paragraph fills up with ports, header names, settings or class names, make it
  an SVG figure that holds the exact values, and let a sentence or two of plain English say what the figure shows.
- **Show real code and manifests,** trimmed, from the repository, where the reader would want to copy them.
- **Footnotes** hold what only some readers need (`smarter-writing`, "Choose the details"). Mark the place with a linked
  superscript, `[¹](#note-1)`, and put the notes under a last `## Footnotes` heading. `md2wp.py` doesn't write anchors, so
  add `id="note-1"` to that heading in the block markup, as the post's other anchored headings have.
- **Give a cost** as one round figure, e.g. "starts at around $22 per month".
- **A story** also tells what went wrong and what it cost, with equal candor about people and the agent. Credit
  accurately. One metaphor may carry the whole piece if it truly fits.

## 4. Ending

End on the last section, or with a conclusion that adds something. **Takeaways** are a good form of conclusion for a long
practical article, as a few bullets that the reader can apply to their own work, the most valuable first. A short list
of links may follow. The site adds the author's signature by itself.

## 5. Voice

- **Conversational and confident.** "We" for the project, "you" for the reader, "I" for the author's opinions and
  experience, and contractions throughout. Use only opinions and memories that the user has given you.
- **Candid.** Admit mistakes and limits in plain words. A wry remark or a rare word ("behooves") is welcome once or twice
  in a post, and so is an emoji (😬 🤩) as a reaction, about one per thousand words.
- **Straight to the subject.** The opening paragraph may say, in one sentence, what the article sets out to do
  (`smarter-writing`, "The opening paragraph sets the stage"). After that, write about the thing itself, and leave out
  announcements of what is coming, remarks about the article, and remarks about the reader.
- **Research stays in the background.** When the user hands you an article or paper as a reference, cover its points in
  your own words without naming it. Facts from public sources that you found yourself may be linked.
- **Every term makes sense to a stranger.** "The hooks" becomes "the checks that run before each commit". A running copy
  of Smarter is a "Smarter installation". Link Claude Code at first mention to
  `https://claude.com/product/claude-code`.
- **Colons are for emphasis,** once or twice in a post, headings, labels and captions included. Join the thoughts with a
  word that says how they relate:

  | Colon                                         | Rewrite                                                                      |
  | --------------------------------------------- | ---------------------------------------------------------------------------- |
  | A QuerySet is lazy: it describes a query.     | A QuerySet is lazy, so it only describes a query until you ask for the rows. |
  | The result: every cache hit costs one query.  | As a result, every cache hit costs one query.                                |
  | - Budgets: a cap on what a chatbot can spend. | - A budget caps what a chatbot can spend.                                    |
  | ## Challenge 1: Expensive queries             | ## Expensive queries                                                         |

- **Headings are headings,** never bold lines, and lists have blank lines around them.

[references/example-anatomy.md](references/example-anatomy.md) shows the author's voice in a published essay.

## 6. Length

Stop when the argument is made. Most articles need 1,000 to 2,000 words, and a flagship essay may run longer. When the
user gives a reading time, land within a minute of it:

```bash
skills/blog.smarter.sh-blog-post/scripts/reading-time.sh <post.md>
```

## 7. Public-repo hygiene

Posts are public. Write "a production host" or `<your-smarter>` in place of any real host, customer, database or
namespace that a commit body names. Describe a security fix once its commit is public, in terms of what was exposed.

## 8. Before handing it over

1. Make every revision pass in `smarter-writing`, "Revise".
2. Run both checkers. The first has no paragraph openings left to fix, and the second passes.

   ```bash
   skills/smarter-writing/scripts/check-prose.py <post.md>
   skills/blog.smarter.sh-blog-post/scripts/check-colons.py <post.md>
   ```

3. Trace every number and claim to your notes. Check that linked commits are on `main`
   (`git branch -r --contains <sha>`), that GitHub paths exist at `HEAD`, and that each docs link has its `.rst` under
   `docs/source/`.
4. Save the draft to `~/desktop/blog-<slug>.md` when the user will publish it, and in your scratchpad when you will.
   After publication the live post is the only copy, so read it and edit it there (`blog.smarter.sh-publish`). To read any
   post in full, use [scripts/fetch-post.sh](scripts/fetch-post.sh), because WebFetch returns a summary.
5. In your reply, list what the user should check: estimates, anything said in their voice that they didn't tell you,
   and links that you couldn't open. Suggest a few Envato search terms for the featured image.
