# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

from __future__ import annotations

import time
from pathlib import Path

import httpx
import pytest

from fakehn import FakeHN
from hnless.api import HNError
from hnless.config import Config, dump_default_config, load_config, parse_config
from hnless.history import History
from hnless.keymap import KeySequencer
from hnless.reader import _extract_builtin, extract_article, fetch_article


def test_history_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "history.sqlite"
    history = History(path)
    assert history.mark(1, 10) is None
    previous = history.mark(1, 12)
    assert previous is not None
    assert previous.comment_count == 10
    history.close()
    reopened = History(path)
    visit = reopened.get(1)
    assert visit is not None
    assert visit.comment_count == 12
    assert 1 in reopened
    assert reopened.get_many([1, 2]).keys() == {1}


def test_history_prunes_and_survives_bad_path(tmp_path: Path) -> None:
    path = tmp_path / "history.sqlite"
    history = History(path)
    history.mark(1, 1)
    history._db.execute("UPDATE visits SET visited_at = ?", (time.time() - 400 * 86400,))
    history._db.commit()
    history.close()
    assert History(path, retention_days=180).get(1) is None
    blocker = tmp_path / "file"
    blocker.write_text("")
    broken = History(blocker / "history.sqlite")
    assert broken.warning is not None
    broken.mark(5, 1)
    assert 5 in broken


def test_config_defaults_and_overrides(tmp_path: Path) -> None:
    config, warnings = load_config(tmp_path / "missing.toml")
    assert config == Config()
    assert warnings == []
    path = tmp_path / "config.toml"
    path.write_text(
        'theme = "nord"\n'
        "timeoutlen = 300\n"
        "page_size = 0\n"
        "mouse = 1\n"
        "colour = 3\n"
        "[keys.navigation]\n"
        '"<C-j>" = "cursor_down"\n'
        '"j" = "<Nop>"\n'
        "[keys.thread]\n"
        '"<Space>" = "toggle_fold"\n'
    )
    config, warnings = load_config(path)
    assert config.theme == "nord"
    assert config.timeoutlen == 300
    assert config.page_size == 30  # a bad value keeps the default
    assert len(warnings) == 3  # page_size, mouse, colour
    sequencer = KeySequencer(config.keymap)
    contexts = ("thread", "item", "navigation", "global")
    assert sequencer.feed("<C-j>", contexts).action == "cursor_down"
    assert sequencer.feed("<Space>", contexts).action == "toggle_fold"


def test_config_rejects_malformed_keys_and_toml(tmp_path: Path) -> None:
    _, warnings = parse_config({"keys": {"navigation": {"j": 3}}})
    assert len(warnings) == 1
    assert "[keys]" in warnings[0]
    path = tmp_path / "config.toml"
    path.write_text("theme = ")
    config, warnings = load_config(path)
    assert config == Config()
    assert len(warnings) == 1


def test_dumped_config_is_valid_toml_when_uncommented() -> None:
    import tomllib

    text = dump_default_config()
    assert "# [keys.thread]" in text
    lines = []
    for line in text.splitlines():
        stripped = line.removeprefix("# ")
        is_entry = stripped.startswith(("[keys.", '"')) or "=" in stripped.split("#")[0]
        if is_entry and not stripped.startswith(("  ", "All")):
            lines.append(stripped)
    data = tomllib.loads("\n".join(line for line in lines if not line.startswith("browser")))
    config, warnings = parse_config(data)
    assert warnings == []
    assert config.keymap.bindings == Config().keymap.bindings


ARTICLE = (
    "<html><head><title> A  Title </title><script>var x</script></head><body>"
    "<nav>Home | About</nav><header>Site</header>"
    "<article><h2>Heading</h2><p>Some <em>emphasised</em> text with a "
    '<a href="/rel">relative link</a> and *stars*.</p>'
    "<pre>code\n  indented</pre><blockquote>Quoted</blockquote>"
    "<ul><li>one</li><li>two</li></ul>" + "<p>" + "filler " * 80 + "</p></article>"
    "<footer>Copyright</footer></body></html>"
)


def test_builtin_extractor() -> None:
    article = _extract_builtin(ARTICLE, "https://example.com/post")
    assert article.title == "A Title"
    blocks = article.markdown.split("\n\n")
    assert blocks[0] == "## Heading"
    assert blocks[1] == (
        "Some *emphasised* text with a [relative link](https://example.com/rel) and \\*stars\\*."
    )
    assert blocks[2] == "```\ncode\n  indented\n```"
    assert blocks[3:6] == ["> Quoted", "- one", "- two"]
    assert "Home" not in article.markdown
    assert "Copyright" not in article.markdown


def test_extract_article_prefers_trafilatura_when_available() -> None:
    pytest.importorskip("trafilatura")
    article = extract_article(ARTICLE, "https://example.com/post")
    assert "emphasised" in article.markdown
    assert "Copyright" not in article.markdown


async def test_fetch_article(hn: FakeHN, http: httpx.AsyncClient) -> None:
    article = await fetch_article(http, "https://blog.example.com/rust-2")
    assert "big release" in article.markdown
    hn.articles["https://example.com/paper.pdf"] = ("application/pdf", "%PDF")
    with pytest.raises(HNError, match="Not a web page"):
        await fetch_article(http, "https://example.com/paper.pdf")
    with pytest.raises(HNError, match="HTTP 404"):
        await fetch_article(http, "https://nowhere.example.com/")
