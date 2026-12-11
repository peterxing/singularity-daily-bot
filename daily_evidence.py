"""
Evidence from The Singularity Daily and The Transhuman Daily for one forecasting question.

Both shows publish every story they cover, each checked against a primary source or a major outlet when it aired,
as public JSON on peterxing.com (the Daily's GitHub Pages site). The Singularity Daily also tracks public
prediction-market prices on AI, robots, self-driving, space, brain-computer interfaces, energy and work. This module
finds the stories and market prices that bear on a question and formats them for the bot's research.

It deliberately leaves out everything that is Peter Xing's own forecast: each story's links to the forecasts in The
Hitchhiker's Guide to the Singularity, and each market's comparison with them. FutureEval's rules say a bot's forecast
must not be influenced by its owner's forecasts, so only facts (what happened, when, and the source) and public market
prices go in.

Standard library only, so it can be tested without the bot's dependencies:
    python -m unittest discover -s tests
    python daily_evidence.py "Will OpenAI release GPT-7 before July 2027?"
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

logger = logging.getLogger(__name__)

DEFAULT_BASE = "https://peterxing.github.io/singularity-daily/"
# (folder under the site, show name)
SHOWS = (("daily", "The Singularity Daily"), ("daily/th", "The Transhuman Daily"))
MARKETS_FILE = "daily/data/markets.json"

# English stopwords plus the boilerplate of forecasting questions, which matches every story and so carries no signal
STOPWORDS = frozenset(
    """
    a about above after again against all also am among an and any are as at be because been before being below
    between both but by can could did do does doing done down during each either else end ends ever every few for from
    further had has have having he her here hers him his how however if in into is it its itself just least less like
    made make makes may might more most much must my no nor not now of off on once one only or other our ours out over
    own per same shall she should since so some still such than that the their theirs them then there these they this
    those through thus to too under until up upon us via was we were what when where whether which while who whom whose
    why will with within without would yes yet you your
    according announce announced announcement announces annual date dates day days during early first following given
    happen happens last late later latest least month months new next number official officially percent question
    questions report reported reporting reports resolve resolved resolves resolution say says said source sources state
    states stated time times today week weeks year years
    january february march april may june july august september october november december
    jan feb mar apr jun jul aug sep sept oct nov dec
    metaculus credible publicly public outlet outlets news
    """.split()
)

_TOKEN = re.compile(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*")
# spelling variants the two shows and question writers use interchangeably
SYNONYMS = {"ageing": "aging", "aeroplane": "airplane", "tyre": "tire", "programme": "program", "licence": "license"}
# Capitalised words, acronyms and model IDs (GPT-7, H200, gpt-6.2): the names a question is about
_ANCHOR = re.compile(
    r"(?<![A-Za-z0-9])([A-Z][A-Za-z0-9]*(?:[-.][A-Za-z0-9]+)*|[a-z]+[-.]?[0-9][A-Za-z0-9]*(?:[-.][A-Za-z0-9]+)*)(?![A-Za-z0-9])"
)
_WEEKDAYS = frozenset("monday tuesday wednesday thursday friday saturday sunday".split())


def _stem(t: str) -> str:
    """A light plural stemmer: models -> model, companies -> company, chips -> chip (not 'gas' or 'class')."""
    if len(t) > 4 and t.endswith("ies"):
        return t[:-3] + "y"
    if len(t) > 4 and t.endswith(("ches", "shes", "xes", "sses", "zes")):
        return t[:-2]
    if len(t) > 3 and t.endswith("s") and not t.endswith(("ss", "us", "is")):
        return t[:-1]
    return t


def tokenize(text: str) -> list[str]:
    """Lower-case word tokens without stopwords or bare numbers; compound tokens (gpt-6, h200) also add their parts."""
    out: list[str] = []
    for raw in _TOKEN.findall((text or "").lower().replace("\u2019", "'")):
        parts = [raw] + (re.split(r"[.\-]", raw) if ("-" in raw or "." in raw) else [])
        for t in parts:
            t = t.strip(".-")
            if len(t) < 2 or t in STOPWORDS or t.isdigit():
                continue
            t = _stem(t)
            out.append(SYNONYMS.get(t, t))
    return out


@dataclass
class Doc:
    kind: str  # "story" or "market"
    show: str
    when: str  # YYYY-MM-DD
    title: str
    text: str
    sources: list[tuple[str, str]] = field(default_factory=list)
    extra: dict = field(default_factory=dict)
    terms: dict = field(default_factory=dict)  # term -> count
    length: int = 0


def _days_between(a: str, b: date) -> int:
    try:
        return (b - date.fromisoformat(a[:10])).days
    except ValueError:
        return 9999


class DailyEvidence:
    """Loads both shows' public stories and the Daily's tracked markets once, then answers many questions."""

    def __init__(
        self,
        base: str | None = None,
        max_age_days: int = 180,
        max_stories: int = 6,
        max_markets: int = 3,
        max_market_age_days: int = 10,
        today: date | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.base = base or os.getenv("SINGULARITY_DAILY_DATA") or DEFAULT_BASE
        self.max_age_days = max_age_days
        self.max_stories = max_stories
        self.max_markets = max_markets
        self.max_market_age_days = max_market_age_days
        self.today = today or datetime.now(timezone.utc).date()
        self.timeout = timeout
        self.stories: list[Doc] = []
        self.markets: list[Doc] = []
        self.df: dict[str, int] = {}
        self.avg_len = 1.0
        self._loaded = False
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ loading
    def _read_json(self, rel: str):
        if self.base.startswith(("http://", "https://")):
            url = self.base.rstrip("/") + "/" + rel
            req = urllib.request.Request(url, headers={"User-Agent": "singularity-daily-bot"})
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        with open(os.path.join(self.base, *rel.split("/")), encoding="utf-8-sig") as f:
            return json.load(f)

    def load(self) -> "DailyEvidence":
        with self._lock:
            if self._loaded:
                return self
            stories: list[Doc] = []
            for folder, show in SHOWS:
                try:
                    index = self._read_json(f"{folder}/data/index.json")
                except Exception as e:  # one show being unreachable shouldn't stop the other
                    logger.warning(f"Daily evidence: couldn't read {show}'s index: {e}")
                    continue
                dates = sorted(
                    {
                        str(ep.get("date"))
                        for ep in index.get("episodes", [])
                        if ep.get("date") and 0 <= _days_between(str(ep.get("date")), self.today) <= self.max_age_days
                    },
                    reverse=True,
                )
                with ThreadPoolExecutor(max_workers=8) as pool:
                    episodes = list(pool.map(lambda d: self._episode(folder, d), dates))
                for ep in episodes:
                    if ep:
                        stories.extend(self._stories_of(ep, show))
            self.stories = self._dedupe(stories)
            try:
                self.markets = self._markets_of(self._read_json(MARKETS_FILE))
            except Exception as e:
                logger.warning(f"Daily evidence: couldn't read the tracked markets: {e}")
                self.markets = []
            self._index()
            self._loaded = True
            logger.info(f"Daily evidence: {len(self.stories)} stories and {len(self.markets)} open markets loaded")
            return self

    def _episode(self, folder: str, day: str):
        try:
            return self._read_json(f"{folder}/data/episodes/{day}.json")
        except Exception as e:
            logger.warning(f"Daily evidence: couldn't read {folder} episode {day}: {e}")
            return None

    @staticmethod
    def _stories_of(ep: dict, show: str) -> list[Doc]:
        out = []
        for s in ep.get("stories") or []:
            title = str(s.get("title") or "").strip()
            summary = str(s.get("summary") or "").strip()
            if not title:
                continue
            evidence = str(s.get("evidence") or "").strip()  # the Transhuman Daily's "in mice", "Phase 3 trial", ...
            sources = [
                (str(x.get("outlet") or "").strip(), str(x.get("url") or "").strip())
                for x in (s.get("sources") or [])
                if isinstance(x, dict) and (x.get("outlet") or x.get("url"))
            ]
            # Only facts: title, summary, evidence strength, date and sources. Never s["predictions"] (the Guide's forecasts).
            out.append(
                Doc(
                    kind="story",
                    show=show,
                    when=str(s.get("date") or ep.get("date") or "")[:10],
                    title=title,
                    text=" ".join(x for x in (title, summary, evidence) if x),
                    sources=sources,
                    extra={"summary": summary, "evidence": evidence},
                )
            )
        return out

    @staticmethod
    def _dedupe(stories: list[Doc]) -> list[Doc]:
        seen: set[str] = set()
        out = []
        for d in sorted(stories, key=lambda d: d.when, reverse=True):
            key = re.sub(r"[^a-z0-9]+", " ", d.title.lower()).strip()
            if key in seen:
                continue
            seen.add(key)
            out.append(d)
        return out

    def _markets_of(self, data: dict) -> list[Doc]:
        platforms = data.get("platforms") or {}
        fetched = data.get("fetched") or {}
        out = []
        for it in data.get("items") or []:
            if it.get("status") != "open" or it.get("prob") is None or it.get("kind") != "binary":
                continue
            platform = str(it.get("platform") or "")
            when = str(fetched.get(platform) or data.get("updated") or "")[:10]
            if _days_between(when, self.today) > self.max_market_age_days:
                continue
            close = str(it.get("close") or "")[:10]
            if close and _days_between(close, self.today) > 0:
                continue
            question = str(it.get("question") or "").strip()
            outcome = str(it.get("outcome") or "").strip()
            name = (platforms.get(platform) or {}).get("name") or platform.title()
            # Only the market itself and its price. Never it["compare"] or it["forecast"] (the Guide's forecasts).
            out.append(
                Doc(
                    kind="market",
                    show=name,
                    when=when,
                    title=f"{question} ({outcome})" if outcome else question,
                    text=" ".join(x for x in (question, outcome, str(it.get("event") or "")) if x),
                    sources=[(name, str(it.get("url") or ""))],
                    extra={"prob": float(it["prob"]), "change7": it.get("change7"), "close": close},
                )
            )
        return out

    def _index(self) -> None:
        df: dict[str, int] = {}
        total = 0
        for d in self.stories + self.markets:
            counts: dict[str, int] = {}
            for t in tokenize(d.text):
                counts[t] = counts.get(t, 0) + 1
            d.terms = counts
            d.length = sum(counts.values()) or 1
            if d.kind == "story":
                total += d.length
                for t in counts:
                    df[t] = df.get(t, 0) + 1
        self.df = df
        self.avg_len = total / max(1, len(self.stories))

    # ------------------------------------------------------------------ retrieval
    def _idf(self, term: str) -> float:
        n = max(1, len(self.stories))
        df = self.df.get(term, 0)
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def _query_weights(self, question_text: str, criteria: str) -> dict[str, float]:
        weights: dict[str, float] = {}
        for t in tokenize(criteria):
            weights[t] = 0.5
        for t in tokenize(question_text):
            weights[t] = 1.0
        return weights

    def _match(self, d: Doc, weights: dict[str, float]) -> tuple[float, set[str]]:
        """BM25 score and the informative query terms the document shares."""
        n = max(1, len(self.stories))
        k1, b = 1.2, 0.75
        score = 0.0
        informative: set[str] = set()
        for t, w in weights.items():
            tf = d.terms.get(t, 0)
            if not tf:
                continue
            if self.df.get(t, 0) > 0.2 * n:  # in more than a fifth of all stories: too common to signal relevance
                continue
            informative.add(t)
            idf = self._idf(t)
            score += w * idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * d.length / self.avg_len))
        return score, informative

    def _anchors(self, question_text: str) -> list[tuple[re.Pattern, float]]:
        """Patterns for the names the question is about, matched case-sensitively so 'Real Madrid' doesn't match 'real-world',
        each with the share of stories that mention it (a broad name like 'China' needs more corroboration than 'Neuralink').

        A name counts if it's capitalised (but not a capitalised function word such as 'Will' or a month or weekday), an
        acronym, or a model ID with digits, and appears in at most a fifth of all stories (so 'AI' is too common to anchor
        on, and 'US' is a stopword).
        """
        n = max(1, len(self.stories))
        found: dict[str, tuple[re.Pattern, float]] = {}
        for m in _ANCHOR.finditer(question_text or ""):
            surface = m.group(1).strip(".-")
            low = surface.lower()
            if not surface:
                continue
            # "Will", "What", "How", months and other capitalised function words are stopwords; acronyms always count
            if (low in STOPWORDS and not surface.isupper()) or low in _WEEKDAYS:
                continue
            if len(surface) < 3 and not surface.isupper():
                continue
            toks = tokenize(surface)
            if not toks:
                continue
            share = self.df.get(toks[0], 0) / n
            if share > 0.2:
                continue
            pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(surface) + r"(?![A-Za-z0-9])")
            found.setdefault(surface, (pattern, share))
        return list(found.values())

    def find(self, question_text: str, criteria: str = "") -> tuple[list[Doc], list[Doc]]:
        """The relevant stories (newest-weighted, at most max_stories) and open markets (at most max_markets).

        A document must name something the question names (see _anchors) and share at least two informative words with
        it, or three when the only shared names are broad ones (in more than 2.5% of stories). A question that names
        nothing distinctive needs three shared words, two of them uncommon.
        """
        self.load()
        weights = self._query_weights(question_text, criteria)
        if not weights:
            return [], []
        anchors = self._anchors(question_text)
        n = max(1, len(self.stories))

        def relevant(d: Doc, informative: set[str]) -> bool:
            if anchors:
                named = [share for pattern, share in anchors if pattern.search(d.text)]
                if not named:
                    return False
                return len(informative) >= (2 if min(named) <= 0.025 else 3)
            uncommon = [t for t in informative if self.df.get(t, 0) <= max(3, 0.03 * n)]
            return len(informative) >= 3 and len(uncommon) >= 2

        def ranked(docs: list[Doc], limit: int) -> list[Doc]:
            scored = []
            for d in docs:
                score, informative = self._match(d, weights)
                if not relevant(d, informative):
                    continue
                age = max(0, _days_between(d.when, self.today))
                scored.append((score * (0.75 + 0.25 * math.exp(-age / 60)), d))
            if not scored:
                return []
            scored.sort(key=lambda x: (x[0], x[1].when), reverse=True)
            top = scored[0][0]
            return [d for s, d in scored if s >= 0.45 * top][:limit]

        return ranked(self.stories, self.max_stories), ranked(self.markets, self.max_markets)

    # ------------------------------------------------------------------ formatting
    @staticmethod
    def _clip(text: str, limit: int) -> str:
        text = re.sub(r"\s+", " ", text).strip()
        return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "\u2026"

    def format(self, stories: list[Doc], markets: list[Doc]) -> str:
        parts: list[str] = []
        if stories:
            parts.append(
                "## Verified stories from The Singularity Daily and The Transhuman Daily\n"
                "Each was checked against a primary source or a major outlet when it aired; the date is when it happened. "
                "They were found by matching words, so some may not bear on this question."
            )
            for d in stories:
                summary = self._clip(d.extra.get("summary") or "", 320)
                evidence = d.extra.get("evidence")
                src = "; ".join(f"{o}: {u}" if u else o for o, u in d.sources[:2] if o or u)
                line = f"- {d.when} ({d.show}): {d.title}."
                if summary and summary.lower() != d.title.lower():
                    line += f" {summary}"
                if evidence:
                    line += f" Evidence: {evidence}."
                if src:
                    line += f" [{src}]"
                parts.append(line)
        if markets:
            parts.append(
                "## Public prediction-market prices tracked by The Singularity Daily\n"
                "Prices are traders' probabilities as of the date shown; check that each market asks the same thing as this question."
            )
            for d in markets:
                p = d.extra["prob"]
                c7 = d.extra.get("change7")
                move = f"; {c7 * 100:+.1f} points in 7 days" if isinstance(c7, (int, float)) else ""
                close = f"; closes {d.extra['close']}" if d.extra.get("close") else ""
                url = d.sources[0][1] if d.sources and d.sources[0][1] else ""
                parts.append(
                    f'- {d.show}, "{d.title}": {p * 100:.0f}% Yes (as of {d.when}{move}{close}){" " + url if url else ""}'
                )
        return "\n".join(parts)

    def research_for(self, question_text: str, criteria: str = "") -> str:
        """The formatted evidence block for a question, or "" when nothing in the shows' archives bears on it."""
        stories, markets = self.find(question_text, criteria)
        return self.format(stories, markets)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    q = " ".join(sys.argv[1:]) or "Will OpenAI release a new frontier model before the end of the year?"
    print(DailyEvidence().research_for(q) or "(nothing relevant in the shows' archives)")
