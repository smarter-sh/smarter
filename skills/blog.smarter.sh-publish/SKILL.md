---
name: blog.smarter.sh-publish
description: Use when asked to publish, upload, post, update or draft a post on blog.smarter.sh (WordPress) yourself, e.g. "publish the release announcements to the blog", "post this to the WordPress blog", "fix the typo in the v0.21 post", or when asked which release announcement was published last. Covers the credentials in .env, why the scripts log in with a cookie and REST nonce instead of Application Passwords, converting a Markdown post to the Gutenberg blocks the blog uses (md2wp.py), wp.py's whoami/list/get/publish/upload commands, adding screenshots and images, titles, slugs and categories, the draft-check-publish routine, verifying the public page, and choosing which releases to group into one announcement.
---

# Publishing to blog.smarter.sh

[blog.smarter.sh](https://blog.smarter.sh) is a WordPress site. You can read and
publish its posts yourself through the WordPress REST API, with the two scripts
in [scripts/](scripts/). Write the post first, with
`blog.smarter.sh-release-announcement` or `blog.smarter.sh-blog-post`. This
skill only takes a finished Markdown file to a published post.

Publishing is public. A post can be cached, indexed and syndicated before you
take it down. Publish only when the user has asked you to publish. Otherwise
upload a draft and give them the draft's id.

## Credentials

The scripts read `WP_URL`, `WP_USERNAME` and `WP_PASSWORD` from the environment,
or, when they are not set there, from the repository's git-ignored `.env`. The
user keeps them in `.env`, so a fresh shell usually has none of them set, and
that is fine. `WP_URL` is the login page (`https://blog.smarter.sh/wp-login.php`).
The scripts use only its scheme and host.

- Never print, echo or log the password, and never copy it into a file, a
  command line or the conversation. To check that it's set, print its length.
- The account is an administrator. Don't change users, plugins, settings or
  other people's posts.

`wp.py slack` also reads `SLACK_BOT_TOKEN`, `SLACK_BLOG_CHANNEL` and
`SLACK_ANNOUNCEMENTS_CHANNEL` the same way. The token is the "Smarter Developer" Slack app's bot token, the same bot
that answers DMs in The Smarter Project's Slack workspace (see
`docs/source/smarter-framework/smarter-on-kubernetes/slack-bot.rst`). It has
the `chat:write.public` scope, so it can post to a public channel without being
a member. `SLACK_BLOG_CHANNEL` is the id (`C...`) of #general, and
`SLACK_ANNOUNCEMENTS_CHANNEL` the id of #announcements. Treat the token
like the password.

## Why cookie login, not Application Passwords

The REST index (`https://blog.smarter.sh/wp-json/`) lists no authentication
methods. Wordfence turns Application Passwords off, so HTTP Basic auth with
the login password answers `rest_not_logged_in`. `wp.py` logs in the way a
browser does instead:

1. GET `wp-login.php`, which sets the test cookie.
2. POST `log`, `pwd`, `testcookie=1` and `redirect_to=/wp-admin/` to
   `wp-login.php`. A 302 to `/wp-admin/` means success.
3. GET `/wp-admin/admin-ajax.php?action=rest-nonce`, which returns a
   10-character nonce (or `0` when the login failed).
4. Send the session cookies and an `X-WP-Nonce` header on every REST request.

If Wordfence ever adds a CAPTCHA or two-factor login, step 2 will fail.
`wp.py` stops with "login failed". Tell the user. Don't try to get around it.

## How the posts are stored

The posts are Gutenberg block markup, not Markdown or classic HTML:
`wp:heading`, `wp:paragraph`, `wp:list`/`wp:list-item`, `wp:table`,
`wp:quote`, `wp:separator`, and the SyntaxHighlighter plugin's
`wp:syntaxhighlighter/code` for code. [scripts/md2wp.py](scripts/md2wp.py)
converts the Markdown that the release announcements use into exactly those
blocks. Run on `blog.smarter.sh-release-announcement/references/example-v0.16.md`,
it gives the same blocks as the published v0.16 post. So a converted post
opens cleanly in the block editor, and the user can edit it there.

- Supported: ATX headings, paragraphs, one level of `-` or `1.` lists (an
  indented line continues the item), pipe tables, `>` quotes, `---`, fenced
  code, and inline `**bold**`, `*italics*`, `` `code` `` and `[links](url)`.
  An image is `![alt](url "caption")` on a line of its own, and becomes an
  image block linked to the full-size file. A bare YouTube url on a line of
  its own becomes a video embed block. Nested lists, inline images and
  raw HTML are not supported. Keep the post within that.
- Code fences need a language that SyntaxHighlighter has a brush for: `bash`,
  `yaml`, `python`, `jscript`, `sql`, `xml`, `css`, `diff` or `plain`. An
  unknown language, such as `typescript` or `toml`, renders as unhighlighted
  text with curly quotes. md2wp maps `ts`, `typescript`, `js` and `json` to
  `jscript`, `console`, `sh` and `zsh` to `bash`, and `toml`, `ini`, `text`
  and a fence with no language to `plain`. To check that a brush exists, look
  for a 200 from
  `https://blog.smarter.sh/wp-content/plugins/syntaxhighlighter/syntaxhighlighter3/scripts/shBrush<Name>.js`,
  then add it to the map.
- **The H1 and the date line are not part of the content.** The theme prints
  the WordPress title and the publication date above every post, so md2wp drops
  the Markdown's first `# ...` line and the `Month D, YYYY · The Smarter
Project` line after it. Left in, they showed every post's title and date
  twice, and the user had them removed from every published post. `publish`
  uses the H1 as the WordPress title unless you pass `--title`. A date line
  with an update note (`October 21, 2026, updated October 25 for v0.36.20 ·
The Smarter Project`) keeps the note as an italic first paragraph. Never add
  a title, H1 or date to a post's content by hand.

## The commands

```bash
S=skills/blog.smarter.sh-publish/scripts
$S/wp.py whoami                    # {"id": 1, "name": "smarter_blog", "roles": ["administrator"]}
$S/wp.py categories                # 4 announcements Announcements ...
$S/wp.py list --status any         # id, date, status, slug, categories, title
$S/wp.py get 132 --raw /tmp/x.html # a post's metadata, and its block markup
$S/wp.py publish ~/desktop/blog-v0.21-v0.23.md \
  --slug release-v0-21-v0-23 --category 4 --status draft
$S/wp.py publish ... --status publish --id 319   # update post 319, here to publish it
$S/wp.py upload ~/desktop/shot.png --alt "What the image shows"  # id and source_url
$S/wp.py publish ... --id 546 --featured-media 548   # set the featured image (and og:image)
$S/wp.py publish ... --date 2026-04-21T09:00:00      # backdate, only when the user asks
$S/wp.py clear-cache                                 # delete WP Super Cache's page cache
$S/wp.py slack 546 --dry-run                         # print the Slack announcement
$S/wp.py slack 546                                   # post it to Slack
```

`slack` posts "New on the blog: <title>" with the link and Yoast's
og:description, and Slack unfurls the link into a card with the featured image.
It picks the channel from the post's categories: a release announcement
(category 4) goes to #announcements, any other post to #general. It refuses a
post that isn't published.

To add a screenshot, `upload` it and put its `source_url` in an image line.
Resize it to 1680 px wide first (`sips --resampleWidth 1680 in.png --out
<scratchpad>/out.png`). A larger image, such as a 3000 px Retina screenshot,
makes WordPress answer 500 while it builds the resized copies. The file is
saved anyway, but without its large sizes and never moved to
`cdn.blog.smarter.sh`. If that happens, delete the broken media item
(`DELETE media/<id>` with `force=true`) and upload the resized file. Read an
image before uploading it. It is public too, so check it shows no keys,
hostnames, account numbers or customer data.

### Featured images

Every article needs a featured image. The theme shows it on the post and on the
home page's post cards. Release announcements (category 4) have none. Recent
articles use flat, colorful vector illustrations on a white background (people,
robots, browser windows, clouds, in orange, yellow, teal, navy and blue), or a
close-up photo of code, at 1680 px wide and roughly 3:2.

**The Smarter Project has an Envato account**, so licensed stock illustrations
and photos from Envato are the first choice for a featured image. You can't
sign in to Envato or license an item yourself. Suggest two or three search
terms, or Envato items that suit the post, and ask the user to download the
one they pick. Then resize it to 1680 px wide, `upload` it with alt text that
says what it shows, and set it on the post with `publish ... --id <id>
--featured-media <media id>`.

Setting `featured_media` alone changes the image on the page but not Yoast
SEO's `og:image`, which link previews in Slack, LinkedIn and the like use: it
keeps the old image, or none. Saving the content in the same request makes Yoast
rebuild it, which `--featured-media` does. When that request also changes the
status (draft to publish), Yoast can still miss the image, and a second save of
the content fixes it; `publish` checks for this and saves again. Then check
`yoast_head_json.og_image` and the public page's `og:image` (both are the new
file), and run `clear-cache`.

An original illustration that you draw is also fine, when no Envato item fits
or the user would rather not pick one. The featured image of "Getting Started
With smarter-api" (media 437) was made this way, and the user approved it.
Draw an SVG in the same flat style and palette, about the post's own subject,
render it with `rsvg-convert -w 1680 -h 1120`, and read the PNG before
uploading it. Put `xml:space="preserve"` on any text group with
code, or rsvg drops the spaces between words. Don't use trademarked logos,
such as Python's, unless the user asks for them. When they do (a post about
one technology, like Calico on Kubernetes), use the project's official logo, not
a redrawing: the CNCF landscape hosts official SVGs of most cloud-native
projects at `https://raw.githubusercontent.com/cncf/landscape/master/hosted_logos/<name>.svg`,
and Kubernetes' own is `logo/logo.svg` in kubernetes/kubernetes. Embed each one
in your SVG as a nested `<svg>` with its own `viewBox`, at its original
proportions and colors. Before reusing an image from the media library, check that
no other post uses it as its featured image.

`publish` without `--id` creates a new post every time. To change a post, pass
its `--id`, or you'll publish a duplicate. It closes comments, like the earlier
posts.

**Never create a second post for an article that already exists**, not even a
draft "for review". Two posts with one title in wp-admin confuse the user, who
can't tell which one is live. An agent once copied a published post into a
"REVISION of post 376" draft for review, then published the edits to the
original and left the draft behind. The user had it deleted and said never to
do that again. To change an existing post, edit that post by its `--id`. If the
user wants to review edits before they go live, show the changed passages in
the conversation and update the post once they approve.

## Conventions

| Field     | Release announcement                                                         | Example                                                   |
| --------- | ---------------------------------------------------------------------------- | --------------------------------------------------------- |
| Title     | the Markdown's H1, `vX.Y Release: <theme>` or `vX.Y – vX.Z Release: <theme>` | `v0.33 – v0.34 Release: From the Workbench to a Live URL` |
| Slug      | `release-vX-Y`, or `release-vX-Y-vX-Z`                                       | `release-v0-21-v0-23`                                     |
| Category  | 4, Announcements                                                             |                                                           |
| Date line | in the Markdown only, the day you publish                                    | `October 17, 2026 · The Smarter Project`                  |

An article's title is its H1 too. Use the en dash (–) in a version range.

Other articles use category 6 (Artificial Intelligence), 5 (Tutorials, which docs.smarter.sh links to as its tutorials) or 9
(System Management). Run `categories` for the current list. The home page
leaves out category 4 (a Code Snippets snippet, "Home page: hide
Announcements", in wp-admin > Snippets). Announcements are listed in the Main
Sidebar's "Announcements" widget instead. So put release announcements and other
administrative posts in category 4, and never add 4 to an article. Leave the
publication date to WordPress (now) unless the user asks for another date.
Then pass `--date`, put the same date in the Markdown's date line, and make the
post true as of that date: don't cite commits, releases or posts from after
it. Write the draft Markdown in your scratchpad, never on the user's Desktop.

**Once a post is published, the post on the blog is the only source.** Never
keep, recreate or write to a Markdown copy of a published post. To change it,
read its block markup, edit that, and save it back to the post:

```bash
./wp.py get <id> --raw <scratchpad>/<id>.html     # the live block markup
# edit <scratchpad>/<id>.html, then
python3 -c 'import sys; from wp import Blog; Blog().request("POST", "posts/" + sys.argv[1], {"content": open(sys.argv[2]).read()})' <id> <scratchpad>/<id>.html
./wp.py clear-cache
```

The user was furious when an agent recreated a deleted Markdown file on their
Desktop to edit a published article.

Post cards show no excerpt. That is snippet 6, "Post cards: hide excerpts", a
front-end PHP snippet that prints `.entry-card .entry-excerpt { display: none; }`
in `wp_head`. Its CSS goes through PHP because the blog does not serve Code
Snippets' `site-css` snippets. The Code Snippets REST API
(`/wp-json/code-snippets/v1/snippets`) accepts the same login and nonce as
`wp.py`.

Every article ends with the author's signature: "Lawrence McDaniel – Creator of
The Smarter Project", with the name linked to lawrencemcdaniel.com, and a
one-line bio under it. Announcements (category 4) don't.
That is snippet 7, "Posts: author signature", a `the_content` filter plus its
CSS in `wp_head`. So don't write a signature or bio into a post's Markdown: it
would appear twice.

Code blocks have a VS Code dark style, a charcoal background with VS Code's
colors (YAML keys teal, values light blue). That is snippet 8, "Code blocks: VS
Code dark style", which prints its CSS in `wp_footer` at priority 1000, after
SyntaxHighlighter's Default theme, with `body` in each selector so that its
`!important` rules win. Don't change the plugin's theme setting; edit the
snippet. To check a change, render a post with Playwright (it lives in
smarter-console's `node_modules`) and screenshot a `div.syntaxhighlighter`,
because the highlighting is done in the browser.

WP Super Cache serves pages to visitors, and saving a snippet or theme setting
does not clear it. After such a change, delete the whole cache with
`wp.py clear-cache`. It reads the `wpsc_ajax` nonce from
`wp-admin/options-general.php?page=wpsupercache` and POSTs
`action=ajax-delete-cache&path=/&admin=1&nonce=<nonce>` to
`wp-admin/admin-ajax.php`, which answers `0` on success. To confirm, the
`Cached page generated by WP-Super-Cache on <time>` comment at the end of the
home page shows a new time on the next visit. Verify with the plain url, not a `?query` url,
which bypasses the cache and shows you a page that visitors don't get.

## Routine

1. **Find where the announcements stopped.** `wp.py list` shows the latest
   `Release` post in category 4. The release after it is where you start.
   Confirm the current version from `changelogs/CHANGELOG.md` and
   `gh release list`.
2. **Group the releases.** Not every minor version deserves a post. Read
   each changelog from there to now (`changelogs/CHANGELOG-vX.Y.md`, then
   `CHANGELOG.md`). Group versions until a post has at least one headline
   feature that a reader would upgrade for. For example, v0.31 only added
   Brazilian Portuguese to the console that v0.30 made multilingual, so they
   belong in one post. Use themes that hold together: a contract and the SDK
   built on it, or a feature and the fixes that finished it. Ending a group at a
   theme change is better than making every post the same size. Publish the
   groups oldest first, so the newest post is on top of the blog.
3. **Write each post** with `blog.smarter.sh-release-announcement`. List
   every version in the group in its changelog links. Its "What's next" can
   name what the next post covers, which is a fact, not a guess.
4. **Check the colons**, before every upload, including an edit to a
   published post:
   `skills/blog.smarter.sh-blog-post/scripts/check-colons.py <post.md>` must
   pass. To check a post that is already on the blog, run it on the post's
   block markup (`wp.py get <id> --raw <scratchpad>/<id>.html`).
5. **Upload a draft**, then check the rendered HTML, which `wp.py` can read
   while the post is a draft:

   ```bash
   cd skills/blog.smarter.sh-publish/scripts && python3 -c '
   import re
   from wp import Blog
   r = Blog().request("GET", "posts/<id>", context="edit")["content"]["rendered"]
   print(re.findall(r"<pre class=\"brush: \w+", r))   # one per code fence
   text = re.sub(r"<[^>]+>", "", re.sub(r"<pre.*?</pre>", "", r, flags=re.S))
   print(re.findall(r"\*\*|`|\]\(", text))           # leftover Markdown: should be []
   '
   ```

   Every code fence must appear as a `brush:`. A code block that renders as a
   plain `<div>` has an unknown language.

6. **Publish** with `--status publish --id <id>`, if the user asked you to.
7. **Verify the public page.** `curl -sL -o /dev/null -w '%{http_code}' <link>`
   gives 200, and the page's `<title>` is the post's title.
8. **Announce it in Slack.** The user wants every newly published release
   announcement posted to #announcements, and every other article to #general;
   `wp.py slack` chooses between them by category. Run `wp.py slack <id>` once the
   public page checks out, and `clear-cache` has run, so the unfurl shows the
   right og:image. Do this only when a post goes from draft to published, once
   per post. Don't announce an edit, a typo fix or a republish of a post that
   was already live; a second message in Slack can't be taken back quietly.
   Grouped releases published together get one message each.
9. **Report** each post's link, which releases it covers, the Slack
   announcement, and the claims to review (see the release announcement
   skill's last section).

## Pitfalls

- The host shell is zsh. `${(P)name}` reads a variable by name, and an unquoted
  `--include=*.py` is a glob error. Pass arguments to the scripts quoted.
- Make sure a YouTube video is public or unlisted before you publish a post
  that embeds it. WordPress caches a failed oEmbed lookup for a private video,
  and re-saving the post or clearing the page cache doesn't refresh it, so the
  player stays blank after the video goes public. The cache is keyed by url, so
  switching between the `youtu.be/<id>` and `youtube.com/watch?v=<id>` forms
  forces a new lookup. Check for an `<iframe` on the public page.
- `.env` is git-ignored. Make sure it stays that way (`git check-ignore .env`),
  and never add the credentials to a skill, a script or a commit.
- Never republish a published post from Markdown with `--id`. The user may
  have edited it in WordPress, and their edit would be lost. Edit the live
  block markup instead (see Conventions).
