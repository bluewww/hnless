# hnless

A Hacker News client for the terminal, with vim keys. Think of it as `less` for Hacker News.

![Front page](docs/feed.png)
![A thread](docs/thread.png)

## Features

- All story lists: Top, New, Best, Ask, Show and Jobs, as tabs. More stories load as you scroll.
- Threads you can fold like code in vim (`za`, `zM`, `zR`), and move through by sibling, parent
  or top-level comment.
- New comments since your last visit are marked, and `]n` jumps to them.
- Log in to upvote, downvote, favorite, hide, reply and submit. You can write replies in your
  own editor.
- Search with Algolia, with filters like `author:pg type:comment sort:date points>100`.
- User pages with karma, about text, submissions, comments and favorites.
- A reader that shows the linked article in the terminal.
- Vim keys everywhere: counts (`5j`, `3gt`, `10G`), `gg`, `G`, `<C-d>`, `/`, `n`, `*`, and a `:`
  command line with history and completion.
- Any key can be changed in a config file.

## Install

You need Python 3.11 or newer. Install from GitHub with pipx:

```sh
pipx install "hnless[reader] @ git+https://github.com/bluewww/hnless.git"
```

or with uv:

```sh
uv tool install "hnless[reader] @ git+https://github.com/bluewww/hnless.git"
```

From a checkout of the repository, use `pipx install ".[reader]"` or
`uv tool install ".[reader]"` instead.

The `reader` extra installs [trafilatura], which gives better results in the article reader.
Without it, a simpler built-in extractor is used.

[trafilatura]: https://trafilatura.readthedocs.io/

## Usage

```sh
hnless                    # front page
hnless new                # top, new, best, ask, show or jobs
hnless 8863               # an item by id
hnless 'https://news.ycombinator.com/item?id=8863'
hnless -u pg              # a user
hnless -s 'risc-v sort:date'
```

Press `?` to see all keys. Type `:q` to quit.

### Keys

| Keys | Where | What it does |
| --- | --- | --- |
| `j` `k`, `5j` | all | move down or up |
| `gg` `G`, `10G`, `:10` | all | go to the first, last or nth entry |
| `<C-d>` `<C-u>` `<C-f>` `<C-b>` | all | scroll half a page or a page |
| `<C-e>` `<C-y>`, `zt` `zz` `zb` | all | scroll the view |
| `H` `M` `L` | all | top, middle or bottom of the screen |
| `/` `n` `N` | all | search in the current view |
| `gt` `gT` `<Tab>`, `3gt` | feeds, user page | change tab (or click on a tab) |
| `<CR>` `l` | lists | open the comments |
| `o` `O` | lists, threads | open the link, or the HN page, in your browser |
| `v` | lists, threads | read the article in the terminal |
| `gx` | lists, threads | pick a link from the item |
| `u` | lists, threads | open the author's page |
| `yy` `yh` `yc` | lists, threads | copy the link, the HN link or the comment text |
| `+` `-` `f` `x` | lists, threads | upvote, downvote, favorite, hide |
| `za` `<CR>` | threads | fold or unfold replies |
| `zo` `l`, `zc` `h` | threads | unfold, fold (`h` goes to the parent if already folded) |
| `zM` `zR` | threads | fold or unfold everything |
| `J` `K`, `]]` `[[`, `gp` | threads | next or previous sibling, top-level comment, parent |
| `]n` `[n` | threads | next or previous new comment |
| `*` | threads | find all comments by this author |
| `r` | threads | reply |
| `s` | all | search Hacker News |
| `R` | all | reload |
| `q` `<C-o>`, `gh` | all | go back, go to the front page |
| `:q` `ZZ` | all | quit |

You can also use a mouse: click a tab to open it, double-click an entry to open or fold it,
and use the back and forward buttons on the side of the mouse like in a browser. Going back
keeps the page, so forward brings it back as you left it. `:forward` does the same as the
forward button, and you can bind a key to `forward`. Not every terminal sends the side buttons.

When you write a reply, `Ctrl+S` sends it, `Ctrl+O` opens it in your editor, and `Esc` closes
the dialog and keeps a draft.

### Commands

| Command | What it does |
| --- | --- |
| `:q` | quit |
| `:top` `:new` `:best` `:ask` `:show` `:jobs` | open a feed |
| `:item <id or url>` | open a story or comment |
| `:user <name>` | open a user page |
| `:search [query]` | search |
| `:login [user]`, `:logout` | log in or out |
| `:submit` | submit a story |
| `:e` | reload |
| `:colo <theme>` | change the theme |
| `:noh` | clear the search highlight |
| `:<n>` | go to entry n |
| `:<action>` | run any action by name, like `:close_all_folds` |

`<Up>` and `<Down>` bring back earlier commands. `<Tab>` completes.

### Search filters

| Filter | Meaning |
| --- | --- |
| `type:` | `story` (default), `comment`, `ask`, `show`, `job`, `poll`, `front` or `all` |
| `author:` or `by:` | only this user |
| `story:<id>` | comments on one story |
| `sort:` | `relevance` (default) or `date` |
| `points>N`, `comments<=N` | compare with `>`, `>=`, `<`, `<=` or `=` |
| `after:` or `before:` | a date like `2026-01-31`, or an age like `12h`, `7d`, `2w`, `3m`, `1y` |

## Configuration

Run `hnless --dump-config` to print a config file with all options, keys and actions, each
commented out. Save it as `~/.config/hnless/config.toml` and change what you need. You can also
use `--config` or `$HNLESS_CONFIG` to point to another file.

```toml
theme = "gruvbox"          # any Textual theme; hacker-news and hacker-news-light are built in
browser = "firefox"        # or "w3m {url}" together with browser_in_terminal = true
editor = "nvim"            # for replies; default is $VISUAL, then $EDITOR
timeoutlen = 600           # ms to wait for the next key of a sequence, like in vim

[keys.navigation]
"<C-j>" = "cursor_down"
"<C-k>" = "cursor_up"

[keys.thread]
"<Space>" = "toggle_fold"  # only in threads; elsewhere <Space> still scrolls
"-" = "<Nop>"              # turn off downvoting
```

Keys are bound per context. Each screen uses a few contexts, and the more specific one wins.
A thread uses `thread`, `item`, `navigation` and `global`. The front page uses `tabs`, `list`,
`item`, `navigation` and `global`.

## Login and privacy

Log in with `:login`, or just upvote or reply and the login dialog opens. HN has no API for
writing, so hnless uses the website like a browser without JavaScript does.

hnless saves only the session cookie, never your password. The file is readable only by you and
lives in `~/.local/state/hnless/` on Linux, next to your read history. Use `--no-state` if you
don't want anything saved.

## How it works

```
src/hnless/
  keymap.py      vim key notation, contexts, counts and key sequences
  thread.py      folds and moving around in a comment tree
  search.py      search filters to Algolia parameters
  api/client.py  official API and Algolia, with a cache and limited parallel requests
  api/web.py     logged-in actions on the website (api/scrape.py reads the HTML)
  reader.py      article to Markdown
  ui/            the Textual app: screens, a virtual list, status line and command line
```

Comments come from the official API, in the order HN ranks them. They load one level at a
time, so the top-level comments show up first.

Lists and threads only draw the lines you can see, and cache what they have drawn. A thread
with 2000 comments still reacts in about 20 ms per key.

There is no C code. Most of the time is spent waiting for the network, so C would not make it
faster, only harder to install.

## Development

```sh
uv sync --group dev --extra reader
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

The tests run the whole app against a fake Hacker News, so they need no network.

## Limitations

- Logged-in actions read HN's HTML. If HN changes its pages, they can break until hnless is
  fixed. Reading uses the official API and is not affected.
- You can't edit, delete or flag comments yet, or create an account.
- If HN asks for a CAPTCHA at login, log in once in a browser, then try again.

## License

MIT. Copyright (c) 2026 bluewww. See `LICENSE`.
