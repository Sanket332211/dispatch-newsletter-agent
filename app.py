import base64
import os
from secrets import compare_digest
from time import monotonic
from threading import Lock
from uuid import uuid4

from flask import Flask, abort, render_template, request, send_from_directory, session
from limits import shared_budget
from agent import GOAL, OUT, approve, run_newsletter_agent

app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=64000, TRUSTED_HOSTS=["localhost", "127.0.0.1"])
PUBLIC = os.getenv("DISPATCH_PUBLIC") == "1"
app.secret_key = os.urandom(32)
if PUBLIC:
    app.config.update(TRUSTED_HOSTS=[os.environ.get("RENDER_EXTERNAL_HOSTNAME", "localhost")],
                      SESSION_COOKIE_SECURE=True, SESSION_COOKIE_SAMESITE="Lax")
pending = {}
lock = Lock()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.after_request
def protect(response):
    response.headers.update({"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                             "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
    return response


@app.route("/", methods=["GET", "POST"])
def home():
    goal = request.form.get("goal", GOAL)
    configured = bool(os.getenv("GEMINI_API_KEY", "").strip())
    engine = request.form.get("engine", "gemini" if configured or not PUBLIC else "demo")
    human = request.form.get("mode") == "human"
    token = request.form.get("token")
    result = error = downloads = None
    owner = session.setdefault("owner", uuid4().hex)
    csrf = session.setdefault("csrf", uuid4().hex)
    if request.method == "POST":
        # Bind public submissions to the session that loaded the form.
        if PUBLIC:
            supplied = request.form.get("csrf", "")
            if not supplied.isascii() or not compare_digest(csrf, supplied):
                return render_template("index.html", public=True, csrf=csrf, goal=GOAL,
                                       engine="demo", error="Session expired. Please generate again."), 403
        elif request.headers.get("Origin", request.host_url.rstrip("/")) != request.host_url.rstrip("/"):
            abort(403)
        try:
            if token:
                with lock:
                    entry = pending.get(token)
                    if entry and entry[0] == owner and monotonic() < entry[1]:
                        result = entry[2]
                    if not result:
                        raise ValueError("Draft expired or already approved. Generate a new issue.")
                    goal, engine, human = result["goal"], result["engine"], True
                    result = approve(result, request.form["subject"], request.form.getlist("summary"))
                    del pending[token]
            else:
                if PUBLIC and engine == "gemini":
                    if not configured:
                        raise ValueError("Gemini is not configured. Select publisher excerpts or offline demo.")
                    shared_budget.start(owner)
                key = "" if PUBLIC else request.form.get("gemini_key", "")
                result = run_newsletter_agent(goal, human, engine, gemini_key=key)
                if human:
                    token = uuid4().hex
                    with lock:
                        if len(pending) >= 30:
                            pending.pop(next(iter(pending)))
                        pending[token] = (owner, monotonic() + 1800, result)
        except (ValueError, OSError) as exc:
            error = str(exc)
    if PUBLIC and result and result.get("file"):
        downloads = {
            "html": base64.b64encode(result["html"].encode()).decode(),
            "eml": base64.b64encode(result["mail_bytes"]).decode(),
        }
    return render_template("index.html", public=PUBLIC, configured=configured, csrf=csrf, downloads=downloads, goal=goal, engine=engine, human=human,
                           token=token, result=result, error=error)


@app.get("/outbox/<name>")
def download(name):
    if PUBLIC:
        abort(404)
    return send_from_directory(OUT, name, as_attachment=True)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8765)
