# The Singularity Daily's forecasting bot

A bot for Metaculus's [FutureEval](https://www.metaculus.com/futureeval/) AI forecasting tournaments: the US$50k seasonal
Bot Tournament (new seasons start every January, May and September) and the US$1k MiniBench every two weeks. It's
Metaculus's [template bot](https://github.com/Metaculus/metac-bot-template) (`main.py`, unchanged so upstream updates merge
cleanly) plus `singularity_bot.py`, which adds:

- **An ensemble.** Three Claude Opus 5.5 forecasts and one GPT-6.2 Sol forecast per question, all with high reasoning,
  through OpenRouter. Anthropic's Opus models lead FutureEval's model leaderboard (December 2026). Binary forecasts are the
  plain mean, clamped to 3–97%, which is what the Summer 2026 bot makers found worked best.
- **Research.** AskNews when its keys are set (free for registered bot makers), otherwise GPT-6.2 Sol with OpenRouter's
  native web search; if AskNews fails, the online model is tried before the question is skipped. Then
  [`daily_evidence.py`](daily_evidence.py) adds the stories [The Singularity Daily](https://peterxing.com) and The
  Transhuman Daily have verified (each checked against a primary source or a major outlet, with its date and sources) and
  the public prediction-market prices the Daily tracks, when they bear on the question.
- **Base rate first.** On binary questions the forecaster writes a reference-class base rate before it reads the research,
  so recent news isn't counted twice.
- **A credit reserve.** A run is skipped when the OpenRouter key has less than US$3 left, so a burst of questions can't leave
  forecasts half-made, and the tournament workflow opens one issue to say so.

It never uses Peter Xing's own forecasts. The Daily's public data links each story to the forecasts in *The Hitchhiker's
Guide to the Singularity* and compares each market with them; `daily_evidence.py` drops both, because FutureEval's rules say a
bot's forecast must not be influenced by its owner's. The tests check this.

## Free-only MiniBench pilot ($0)

The separate `free_minibench.py` entry point uses OpenRouter's **free-only** router, a zero token/request/image price ceiling, and no paid search or model fallback. It reuses the existing source-linked public archive (excluding the owner’s predictions), and verifies the token belongs to the existing `peterxingbot` account before forecasting. It keeps the original frontier model configuration unchanged but disables all paid GitHub Actions unless `BOT_PAID_ENABLED=true` is explicitly set. No credit purchase is required (provider availability/rate limits apply).

After completing the required seasonal participation form personally, add the existing `METACULUS_TOKEN` and `OPENROUTER_API_KEY` repository secrets if missing. The Free-only MiniBench workflow is enabled by default every 20 minutes; set `FREE_BOT_ENABLED=false` to pause or `true` to resume. Paid workflows remain disabled unless `BOT_PAID_ENABLED=true` is explicitly set. Code changes trigger a read-only credential preflight. The pilot only forecasts MiniBench questions, not the seasonal tournament or Metaculus Cup, and never previews live questions. Each free model call has an 8,192-token completion ceiling; incomplete or reasoning-only responses fail closed instead of being treated as final answers. Workflow diagnostics record aggregate results and API receipts without logging the actual forecasts or prompts. A free-only dry run may be performed in the official unscored testing area using `uv run python free_minibench.py --mode test_questions --dry-run`.

## Setting it up

Metaculus requires a human to create the account and to receive any prize. These steps are Peter's:

1. **Metaculus account and bot.** Sign in at [metaculus.com](https://www.metaculus.com) (with a personal email, not a
   work one), then go to Settings > [My Forecasting Bots](https://www.metaculus.com/accounts/settings/bots/) > Create Bot.
   The first bot is the primary, prize-eligible one. Copy its API key.
2. **Participation form.** Fill in the first section of the
   [participation form](https://forms.gle/aQdYMq9Pisrf1v7d8) (required for every participant), and optionally apply for the
   donated OpenRouter credits only if eligible. The $0 pilot needs no grant.
3. **AskNews (optional, free).** Make an account at [my.asknews.app](https://my.asknews.app) with the bot account's email,
   then ask AskNews for the free bot-maker tier as the
   [resources page](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/#getting-asknews-setup) explains.
4. **Secrets.** In this repository's Settings > Secrets and variables > Actions, add `METACULUS_TOKEN` and
   `OPENROUTER_API_KEY` (Metaculus's donated key, or your own from [openrouter.ai](https://openrouter.ai/keys)), and, if
   you did step 3, `ASKNEWS_CLIENT_ID` and `ASKNEWS_SECRET` (or `ASKNEWS_API_KEY`).
5. **Test it.** Actions > Test Bot > Run workflow. It forecasts on the unscored
   [bot testing area](https://www.metaculus.com/tournament/bot-testing-area/). Switch to the bot account on Metaculus to
   see its forecasts and its reasoning (in the Private comments).
6. **Enable it.** The free-only MiniBench workflow runs every 20 minutes and forecasts each eligible question once.
   The original paid tournament workflow remains disabled by default.

Prizes are paid by bank transfer through Ramp after a season's questions resolve and Metaculus has verified the winners,
which can include a short call to show the bot working. Ramp pays to
[these countries](https://support.ramp.com/international-transfers-on-ramp-bill-pay).

## Settings

All optional, as repository variables (Settings > Secrets and variables > Actions > Variables); see
[`bot_settings.py`](bot_settings.py) for the full list. The most useful:

| Variable | Default | What it does |
| --- | --- | --- |
| `BOT_FORECASTERS` | `openrouter/anthropic/claude-opus-5.5*3,openrouter/openai/gpt-6.2-sol*1` | The ensemble: `model*runs`, comma-separated |
| `BOT_REASONING_EFFORT` | `high` | `low`, `medium` or `high` |
| `BOT_CREDIT_RESERVE` | `3` | Skip runs when the OpenRouter key has less than this many dollars left |
| `BOT_DAILY_EVIDENCE` | on | `off` stops adding the shows' stories and market prices |
| `TOURNAMENT_ID` | forecasting-tools' current season | e.g. the Spring 2027 tournament's slug once it's announced |
| `BOT_PAUSED` | off | `true` skips the original scheduled paid tournament and Metaculus Cup runs |
| `FREE_BOT_ENABLED` | on | `false` pauses the separate free-only MiniBench pilot |
| `BOT_PAID_ENABLED` | off | `true` explicitly enables paid legacy workflows; leave unset for $0 |

At about four frontier-model forecasts plus research per question, expect roughly US$1–2 a question, or US$400–800 for a
300–400-question season. Fewer runs in `BOT_FORECASTERS` costs less.

## Rules that matter

- **No human in the loop.** Don't preview the bot's forecasts on open or upcoming tournament questions and then change the
  bot because of them, and never rerun it on a question because you dislike its forecast. Test changes on the bot testing
  area, the Metaculus Cup or closed questions. `--dry-run` is for those only.
- **One forecast per question** in the tournament and MiniBench (the workflow skips questions it has already forecast).
- **Comments.** The bot leaves its reasoning as a private comment on every question it forecasts; Metaculus makes them
  public after the question closes.
- **Commercial bots** aren't prize-eligible unless open source. A bot built with only personal time, money and knowledge
  isn't commercial.

## Running it locally

```bash
uv sync
cp .env.template .env          # then fill in METACULUS_TOKEN and OPENROUTER_API_KEY
uv run python singularity_bot.py --mode test_questions
uv run python -m unittest discover -s tests -v
uv run python daily_evidence.py "Will Waymo offer driverless rides in London before June 2027?"
```

---
## The template
This repository contains a simple bot meant to get you started with creating your own bot for the AI Forecasting Tournament. Go to https://www.metaculus.com/futureeval/participate/ for more info and tournament rules (and then go to the  "Getting Started" section of our [resources](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/#want-to-join-the-ai-forecasting-benchmark) page).

**Brand new to this?** You can get a working bot running in about 5 minutes without writing a single line of code — just fork this repo, paste two API keys into GitHub, and click "Run workflow". See **[Quick start](#quick-start--fork-and-use-github-actions)** below.

In this project are 2 files:
- **main.py**: Our recommended template option that uses the [forecasting-tools](https://github.com/Metaculus/forecasting-tools) package to handle a lot of stuff in the background for you (such as API calls). We will update the package, thus allowing you to gain new features with minimal changes to your code.
- **main_with_no_framework.py**: A copy of main.py but implemented with minimal dependencies. Useful if you want a more custom approach.

> **Want a stronger starting point than this template?** This repo is deliberately simple. Several community bots that have out-performed it in past tournaments are open source, and you can fork one of those instead. See the **[Open Source Bots](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/#open-source-bots)** section of the resources page — each entry links to the bot's repo and shows where it placed. The setup below (API keys, GitHub Actions) largely carries over since most of them are built on this template or the same `forecasting-tools` package.


Join the conversation about bot creation, get support, and follow updates on the [Metaculus Discord](https://discord.com/invite/NJgCC2nDfh) 'build a forecasting bot' channel.

### 30min Video Tutorial
This tutorial shows you how to set up our template bot so you can start forecasting in the tournament.

[![Watch the tutorial](https://cdn.loom.com/sessions/thumbnails/fc3c1a643b984a15b510647d8f760685-42b452e1ab7d2afa-full-play.gif)](https://www.loom.com/share/fc3c1a643b984a15b510647d8f760685?sid=29b502e0-cf64-421e-82c0-3a78451159ed)

If you run into trouble, reach out to `ben [at] metaculus [.com]`


### Quick start -> Fork and use Github Actions
The easiest way to use this repo is to fork it, paste in two API keys, and click "Run workflow". After that, the bot will keep forecasting on new questions automatically every 20 minutes — no local setup needed.

1) **Fork the repository**: go to the [repository](https://github.com/Metaculus/metac-bot-template) and click **Fork** in the top right.
2) **Add your two API keys as repository secrets**: in your fork, go to `Settings → Secrets and variables → Actions → New repository secret`. Add these two (names must match exactly, all caps):
   - **`METACULUS_TOKEN`** — create one at https://www.metaculus.com/futureeval/participate/ (see the [resources page](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/#creating-your-bot-account-and-metaculus-token) if you get stuck).
   - **`OPENROUTER_API_KEY`** — get free credits via [this form](https://forms.gle/aQdYMq9Pisrf1v7d8), or make your own key on [OpenRouter](https://openrouter.ai/). You can also use `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `PERPLEXITY_API_KEY`, `ASKNEWS_SECRET`, etc. — these all work out of the box if you set them.
3) **Enable Actions**: click the `Actions` tab, then click `I understand my workflows, go ahead and enable them`.
4) **Run the test workflow to confirm everything works**: go to `Actions → Test Bot → Run workflow → Run workflow` (green button). This forecasts on whatever's currently open in the [bot-testing-area tournament](https://www.metaculus.com/tournament/bot-testing-area/) so you can verify your setup posts forecasts to Metaculus end-to-end. Once the run finishes (~3–5 min), [switch to your bot account](#seeing-your-bots-forecasts) on Metaculus to check that the forecasts landed. They won't show up on your human account.
5) **You're done! (and participation form)**: The `Forecast on new AI tournament questions` workflow is already enabled and will run every 20 minutes, picking up any new tournament questions and skipping ones it has already forecast on. Before you start submitting forecasts, all participants are required to fill out the first section of our [participation](https://forms.gle/aQdYMq9Pisrf1v7d8) form. There are only 3 required questions, so it should be pretty quick. This form is used to help us learn about the demographics and motivations of our community in FutureEval, amplify individual projects/research, and also to collect applications for LLM credits.

To pause your bot, go to `Actions → Forecast on new AI tournament questions → ... (top right) → Disable workflow`.

#### Seeing your bot's forecasts
Your bot's forecasts belong to the bot account, so they won't show up under your own predictions. To see them:
1. Log in to Metaculus with your human account.
2. Click your username (top right) and go to `Settings → My Forecasting Bots`.
3. Click `Switch to bot account` next to your bot.
4. Open a question your bot forecasted on. The end of each run's log (in GitHub Actions or your terminal) links to every question it forecasted. The bot's forecast is on the graph, and its reasoning is in the `Private` comments tab.

See the [resources page](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/#how-to-view-your-bots-comments-and-forecasts) for more details.

#### Testing your changes against the GitHub Actions workflow
You can run any workflow against any branch — no need to merge to `main` first, and no need to fork if you have push access to this repo.

1. Push your branch to GitHub: `git push origin <your-branch>`.
2. In the repo's Actions tab, pick the workflow you want to run (e.g. `Test Bot`) and click **Run workflow** (top right).
3. Use the **"Use workflow from"** dropdown to select your branch instead of `main`, then click the green **Run workflow** button.

The runner checks out your branch and uses the repo's existing secrets — those are scoped to the repo, not the branch, so they work for any branch in the same repo. This works for all three workflows.

### API Keys
Instructions for getting your METACULUS_TOKEN, OPENROUTER_API_KEY, or optional search provider API keys (AskNews, Exa, Perplexity, etc) are listed on the "Getting Started" section of the [resources](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/#want-to-join-the-ai-forecasting-benchmark) page.

### Changing the Github automation
To run a different script under the same workflows, edit the `uv run python main.py` line in the appropriate file under `.github/workflows/` and replace `main.py` with your script. The workflows that exist:
- `test_bot.yaml` — manual-trigger smoke test against the bot-testing-area tournament.
- `run_bot_on_tournament.yaml` — every 20 min on the live AIB tournament + MiniBench.
- `run_bot_on_metaculus_cup.yaml` — every 2 days on the Metaculus Cup.

**To run `main_with_no_framework.py` via GitHub Actions instead of `main.py`:** open the workflow file you want and change `uv run python main.py` to `uv run python main_with_no_framework.py`. That's the only change required.

### Editing in GitHub UI
Remember that you can edit a bot non locally by clicking on a file in Github, and then clicking the 'Edit this file' button. Whether you develop locally or not, when making edits, attempt to do things that you think others have not tried, as this will help further innovation in the field more than doing something that has already been done. Feel free to ask about what has or has not been tried in the Discord, see [other bot's self-descriptions](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/#what-are-other-bots-doing), or read bot's [open source code](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/#open-source-bots). Remember you don't have to build on this template at all — forking one of the higher-ranked [open source bots](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/#open-source-bots) is a perfectly good way to start.

### Run/Edit the bot locally
Local development is optional — most new users can run the bot entirely from GitHub Actions (see [Quick start](#quick-start--fork-and-use-github-actions)). Set up locally only if you want faster iteration on your prompts/code.

#### 1. Clone the repository
```bash
git clone https://github.com/Metaculus/metac-bot-template.git
cd metac-bot-template
```
If you've already forked the repo, replace the URL with your fork's URL (copy it from your fork's page in the browser).

#### 2. Install uv
This project uses [uv](https://docs.astral.sh/uv/) to manage Python and dependencies. Install it with uv's [install docs](https://docs.astral.sh/uv/getting-started/installation/) (works on macOS, Linux, and Windows).

Confirm it is on your `PATH`:
```bash
uv --version
```

You don't need to install Python separately: if you don't have Python 3.11, 3.12 or 3.13, uv downloads one in the next step. Python 3.14 isn't supported yet because `forecasting-tools` relies on `nest_asyncio`, which breaks on 3.14.

#### 3. Install dependencies
From inside the cloned repository:
```bash
uv sync
```
This creates a virtualenv in `.venv` inside the project, so most editors pick it up automatically.

#### 4. Set your API keys
Copy the template and fill in your real keys:
```bash
cp .env.template .env
```
Then open `.env` in any text editor and replace each `REPLACE_ME` with your real key. At minimum you need `METACULUS_TOKEN` and one LLM key (`OPENROUTER_API_KEY` is recommended). See the comments inside `.env.template` for where to get each one.

#### 5. Run the bot
**First run — smoke-test against the [bot-testing-area tournament](https://www.metaculus.com/tournament/bot-testing-area/):**
```bash
uv run python main.py --mode test_questions
```
You'll see a one-line startup banner, forecasting progress logs, then a `🎉 Bot submitted N forecast(s)` banner with direct links to each forecast on Metaculus. To see the bot's forecast on those pages, [switch to your bot account](#seeing-your-bots-forecasts).

**Forecast on live AIB tournament + MiniBench:**
```bash
uv run python main.py --mode tournament
```

**Forecast on the Metaculus Cup:**
```bash
uv run python main.py --mode metaculus_cup
```

**Run the no-framework reference implementation instead:**
```bash
uv run python main_with_no_framework.py
```
This file has no `--mode` flag; it's controlled by the constants at the top of the file (`SUBMIT_PREDICTION`, `USE_EXAMPLE_QUESTIONS`, `TOURNAMENT_ID`, etc.). Flip `USE_EXAMPLE_QUESTIONS = True` to point it at the bot-testing-area tournament instead of the live AIB.

To stop publishing forecasts (dry-run mode):
- `main.py`: set `publish_reports_to_metaculus=False` in the `FallTemplateBot2026(...)` constructor near the bottom.
- `main_with_no_framework.py`: set `SUBMIT_PREDICTION = False` at the top.

### Reviewing how your bot did

Once your questions start resolving, the community-member-maintained optional
[bot-review](https://github.com/LouisP96/metaculus-bot-review) integration scores them and
helps to diagnose any reasoning errors.

```bash
uv run --group integrations bot-review review --resolved-since 30
```

A weekly workflow and a Claude Code skill come with it. See the
[integrations README](integrations/README.md#bot-review).

### Example usage of /news and /deepnews:
If you are using AskNews, here is some useful example code.
```python
from asknews_sdk import AsyncAskNewsSDK
import asyncio

"""
More information available here:
https://docs.asknews.app/en/news
https://docs.asknews.app/en/deepnews

Installation:
pip install asknews
"""

client_id = ""
client_secret = ""

ask = AsyncAskNewsSDK(
    client_id=client_id,
    client_secret=client_secret,
    scopes=["chat", "news", "stories", "analytics"],
)

# /news endpoint example
async def search_news(query):

  hot_response = await ask.news.search_news(
      query=query, # your natural language query
      n_articles=5, # control the number of articles to include in the context
      return_type="both",
      strategy="latest news" # enforces looking at the latest news only
  )

  print(hot_response.as_string)

  # get context from the "historical" database that contains a news archive going back to 2023
  historical_response = await ask.news.search_news(
      query=query,
      n_articles=10,
      return_type="both",
      strategy="news knowledge" # looks for relevant news within the past 60 days
  )

  print(historical_response.as_string)

# /deepnews endpoint example:
async def deep_research(
    query, sources, model, search_depth=2, max_depth=2
):

    response = await ask.chat.get_deep_news(
        messages=[{"role": "user", "content": query}],
        search_depth=search_depth,
        max_depth=max_depth,
        sources=sources,
        stream=False,
        return_sources=False,
        model=model,
        inline_citations="numbered"
    )

    print(response)


if __name__ == "__main__":
    query = "What is the TAM of the global market for electric vehicles in 2025? With your final report, please report the TAM in USD using the tags <TAM> ... </TAM>"

    sources = ["asknews"]
    model = "deepseek-basic"
    search_depth = 2
    max_depth = 2
    asyncio.run(
        deep_research(
            query, sources, model, search_depth, max_depth
        )
    )

    asyncio.run(search_news(query))
```

Some tips for DeepNews:

You will get tags in your response, including:

<think> </think>
<asknews_search> </asknews_search>
<final_response> </final_response>

These tags are likely useful for extracting the pieces that you need for your pipeline. For example, if you don't want to include all the thinking/searching, you could just extract <final_response> </final_response>


### Integrations

The **[integrations/](integrations/)** folder contains example scripts that integrate third-party tools with the bot template:
- **[LightningRod SDK](integrations/README.md#lightningrod-sdk)**: generates forecasting questions from news, to benchmark or train on.
- **[Bot Review](integrations/README.md#bot-review)**: scores your bot's resolved forecasts and shows its reasoning.
- **[Keenable](integrations/README.md#keenable)**: web search researcher that works without an API key.

See the [integrations README](integrations/README.md) for setup and how to add your own.

### Ideas for bot improvements
You can find some ideas of what you can do to improve this template by taking a look at what other bots have done [here](https://www.metaculus.com/notebooks/43497/what-are-other-bots-doing/). You can also look at research done by Metaculus and the field in the [research section](https://www.metaculus.com/notebooks/38928/ai-benchmark-resources/#research-reports-and-overview-of-the-field) of the bot resources page. Asking an LLM to read through everything and give ideas may be a decent place to start. Please try to do something new, or something that is a spinoff (or better implementation) of what others have done. We don't want to test the same idea multiple times.
