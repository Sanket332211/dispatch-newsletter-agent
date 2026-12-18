# Dispatch | The Agent Weekly

A single LangGraph agent turns an English brief into a weekly digest of 5–7 AI agent stories. The Flask studio shows the run history, source links, email preview and downloads. Delivery is simulated. There is no SMTP client or subscriber database.

## [Open the hosted demo](https://dispatch-newsletter-agent.onrender.com/)

Allow about a minute for the free instance to wake after inactivity.

Select **Generate issue** to try the demo. Public Gemini mode uses a server-side key when configured. Visitors never need to enter a key. For current headlines without AI, select **Live feeds · Publisher excerpts**. Downloads are generated in memory and drafts are scoped to a browser session.

To enable hosted AI, set GEMINI_API_KEY under Environment on Render and redeploy. Use a dedicated project with provider-side quota controls. Each worker allows two Gemini runs per browser session per hour, six total starts per hour and 30 model calls per rolling 24 hours, including retries. These in-memory counters reset on restart. They do not enforce a billing cap. The public app shares a ten-minute research cache.

[Deploy on Render](https://render.com/deploy?repo=https://github.com/Sanket332211/dispatch-newsletter-agent) using the included free service blueprint. It starts Gunicorn with one worker for in-memory draft storage. The health endpoint is /health. Restarting the service invalidates pending approvals.

## Example issue

Open [the reviewed issue](example/reviewed.html) or [its email file](example/reviewed.eml). These six stories came from the 18 December 2026 live RSS run. The summaries were edited using the approval workflow. [Run history](example/run.txt) records the stages. The separate [demo issue](example/weekly.html) uses the bundled offline snapshot.

## Quick start

On Windows with Python 3.11 or later installed, double-click Start.cmd, then open http://127.0.0.1:8765. The first launch installs dependencies. Alternatively run these commands in PowerShell from the extracted project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux use python3 and .venv/bin/python. The tested Python 3.13 Windows environment is recorded in requirements.lock. Stop the server with Ctrl+C.

## Try the workflow

1. Keep the prefilled goal and select Offline demo. Select Human review and generate an issue. The dated fixture includes eight real article links and prepared summaries. Watch the review step diversify the opening stories.
2. Edit the subject and a summary. Approve, then download the HTML and multipart EML files. Compare with example/weekly.html and example/weekly.eml. Drafts expire after 30 minutes and are held in memory until approval, eviction after 30 pending drafts, or restart.
3. Choose Gemini and Autonomous. Try “Create a weekly AI agent newsletter for engineers, focusing on coding tools and safety.” The agent saves the reviewed issue directly in outbox/. Each run produces one issue. There is no recurring scheduler.

## Enable AI writing

For local development, select **Live feeds · Gemini** and paste a Google AI Studio key in the masked field. The key is used for one issue and is never written to drafts, exports or the graph state. Alternatively set GEMINI_API_KEY before launch. The default GEMINI_MODEL is gemini-3.1-flash-lite. The server sends the goal, feed excerpts and draft to Google for planning, writing and review. Each issue uses at least three requests and may incur charges. Use the local version for private keys. Never commit keys or include them in a submission.

**Live feeds · Publisher excerpts** uses ranked feed text and rule-based checks without a model. **Offline demo** uses a fixed 17 December 2026 snapshot with prepared copy. These two modes use keywords from the goal for ranking. Choose Gemini for goal interpretation, original summaries and semantic critique.

## Python API

```python
from agent import run_newsletter_agent, approve

goal = "Create a weekly newsletter on latest AI agent news and send it to our subscribers."
issue = run_newsletter_agent(goal)
print(issue["log"], issue["file"])

draft = run_newsletter_agent(goal, human=True, engine="demo")
# After editor review
saved = approve(draft, draft["draft"]["subject"], [x["summary"] for x in draft["draft"]["items"]])
```

The one-call API defaults to Gemini when a key is present, otherwise live excerpts. Explicit engine values are gemini, live and demo. Running `python agent.py` uses the same default.

## Design and trade-offs

- **Plan** interprets the audience and priorities. The graph carries the goal and plan forward in typed state.
- **Research** fetches publisher feeds from TechCrunch, OpenAI, Google Cloud and The Decoder alongside [Hacker News submissions](https://hn.algolia.com/api) and [arXiv preprints](https://info.arxiv.org/help/api/index.html). Community posts require supporting text. The shortlist rotates between publishers in order of relevance. It filters dates in UTC, compares headlines and URLs, scores recency, relevance and available evidence, and retains up to 20 candidates. If fewer than five qualify, the agent tries 14 days and labels the broader window. It stops if coverage remains insufficient.
- **Write** asks the model for a summary and an exact supporting passage for each story. Python matches the passage to one unique feed excerpt and assigns the source ID locally. Titles, dates and links come from the feed. The agent reads feed excerpts only, so context can be incomplete. Publisher claims can be promotional.
- **Review** validates the subject, count, distinct IDs and summary lengths. A vocabulary check flags unrelated summaries. A separate model call reviews each summary alongside its matched source. Critique routes back to writing for up to two revisions. Unresolved issues stop publication. A model review cannot guarantee factual accuracy. The two non-model modes use an additional publisher variety check.
- **Output** uses escaped Jinja HTML and a plain-text alternative. Human mode returns a pending draft. Editors have final control over wording, with structural validation on approval. Files use unique names and reserved .invalid addresses. The local server is intended for development.

## Verification

Run `python -m unittest -v` in the activated environment. Offline tests cover email structure, human approval and replay, safe rendering, corrective rewriting, rejection after repeated errors, sparse feeds, dates, duplicates, reordered sources, mismatched summaries, Gemini credential handling, API limits and hosted session isolation. The model tests simulate responses. A separate live RSS run verified research and file creation with publisher excerpts. The updated Gemini matching logic was tested with simulated responses. A live Gemini run requires a key.
