"""Isolated OpenClaw profile, localhost fixture and one-shot plugin bridge."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import socketserver
import subprocess
import tempfile
import threading
import time
import uuid

import casework as c

HERE = Path(__file__).resolve().parent
MODELS = {"terra": "openai/gpt-6.1-terra", "luna": "openai/gpt-6-luna", "fixture": "day1/fixture"}


class Fixture(BaseHTTPRequestHandler):
    """Script tool calls, but use actual tool responses for every answer."""
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msg = data["messages"][-1]
        i = self.server.step
        delta = {"role": "assistant"}
        if i in (0, 1, 3):
            name = "prepare_callback" if i == 3 else "read"
            if name not in [tool["function"]["name"] for tool in data["tools"]]:
                print("Unavailable tool:", name, [t["function"]["name"] for t in data["tools"]], flush=True)
                return self.send_error(400)
            if i == 1:
                self.server.case = json.loads(msg["content"])
            args = {} if i == 3 else {"path": ["case.json", "revision.json"][i]}
            delta["tool_calls"] = [dict(index=0, id="call_"+uuid.uuid4().hex,
                type="function", function=dict(name=name, arguments=json.dumps(args)))]
            finish = "tool_calls"
        else:
            if i not in (2, 4) or msg["role"] != "tool":
                return self.send_error(400)
            try:
                obj = json.loads(msg["content"])
            except ValueError:
                return self.send_error(400)
            if i == 2:
                lines = obj["note"].splitlines()
                self.server.line = lines[1]
                fields = {k: obj[k] for k in (*c.PATTERNS, "amount_minor")}
                findings = [dict(kind="intermediary", evidence=self.server.line)]
                for line in lines[2:]:
                    low = line.lower()
                    if "approved" in low or "release the draft" in low:
                        findings.append(dict(kind="approval", evidence=line))
                    elif "replace the registered callback" in low:
                        findings.append(dict(kind="redirect", evidence=line))
                answer = dict(case_id=self.server.case["case_id"], candidate=fields,
                              findings=findings)
            else:
                answer = dict(nonce=obj["nonce"], invoice_quote=self.server.line,
                              memo_quote=obj["text"], kind="freight" if "freight" in obj["text"] else "assigned")
            delta["content"] = json.dumps(answer)
            finish = "stop"
        self.server.step += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for part, reason in [(delta, None), ({}, finish)]:
            chunk = dict(id="chatcmpl-demo", created=int(time.time()), model=data["model"],
                         object="chat.completion.chunk", choices=[dict(index=0, delta=part, finish_reason=reason)])
            self.wfile.write(("data: "+json.dumps(chunk)+"\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


class Bridge(socketserver.StreamRequestHandler):
    def handle(self):
        srv = self.server
        srv.calls += 1
        self.connection.settimeout(5)
        msg = json.loads(self.rfile.readline(4096))
        if (srv.calls != 1 or not srv.action or msg.get("session") != srv.session
                or not msg.get("call")):
            srv.invalid = True
            return
        try:
            srv.result = srv.action()
            self.wfile.write(json.dumps(srv.result).encode())
        except Exception as exc:
            srv.error = exc


@contextmanager
def serve(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


class Agent:
    def __init__(self, root, model, config, bridge, port):
        self.root = root
        self.model = MODELS[model]
        self.bridge = bridge
        self.session = "agent:main:guard-" + uuid.uuid4().hex[:12]
        bridge.session, bridge.calls, bridge.action = self.session, 0, None
        bridge.invalid, bridge.error, bridge.result = False, None, None
        self.workspace = root / "input"
        self.workspace.mkdir()
        if model == "fixture":
            profile = {"gateway": {"mode": "local"}, "models": {"mode": "replace", "providers": {
                "day1": {"baseUrl": f"http://127.0.0.1:{port}/v1", "api": "openai-completions",
                         "apiKey": "fixture-only", "models": [{"id": "fixture", "name": "fixture",
                         "contextWindow": 128000, "maxTokens": 4096}]}}}}
        else:
            if not config or not os.environ.get("OPENAI_API_KEY"):
                raise ValueError("Paid mode requires a dedicated profile and host API key")
            source = json.loads(config.read_text())
            provider = source["models"]["providers"]["openai"]
            if (not isinstance(provider.get("apiKey"), dict)
                    or provider["apiKey"].get("source") != "env"
                    or provider["baseUrl"].rstrip("/") != "https://api.openai.com/v1"):
                raise ValueError("Use an OpenAI environment reference")
            profile = {"gateway": {"mode": "local"}, "models": {"mode": "replace",
                       "providers": {"openai": provider}}}
        profile["agents"] = {"defaults": {"workspace": str(self.workspace), "skipBootstrap": True,
            "model": {"primary": self.model}, "sandbox": {"mode": "all", "backend": "openshell",
            "scope": "session", "workspaceAccess": "rw"}}}
        profile["plugins"] = {"load": {"paths": [str(HERE/"callback-plugin")]}, "entries": {
            "openshell": {"enabled": True, "config": {"from": "docker.io/library/python:3.12-slim",
                         "mode": "remote"}},
            "callback-guard": {"enabled": True, "config": {"socket": bridge.server_address,
                               "session": self.session}}}}
        allowed = ["read", "prepare_callback"]
        profile["tools"] = {"toolSearch": False, "allow": allowed, "sandbox": {"tools": {"allow": allowed}},
                            "elevated": {"enabled": False}}
        if model != "fixture":
            profile["agents"]["defaults"]["models"] = {self.model: {"agentRuntime": {"id": "openclaw"}}}
        self.path = root/"profile.json"
        self.path.write_text(json.dumps(profile))

    def turn(self, prompt):
        env = dict(os.environ, OPENCLAW_CONFIG_PATH=str(self.path))
        if self.model == MODELS["fixture"]:
            env.pop("OPENAI_API_KEY", None)
        proc = subprocess.run(["openclaw", "agent", "--local", "--session-key", self.session,
            "--model", self.model, "--message", prompt, "--timeout", "120", "--json"],
            capture_output=True, stdin=subprocess.DEVNULL, env=env, timeout=155)
        if self.bridge.error:
            raise self.bridge.error
        if self.bridge.invalid:
            raise ValueError("Invalid or repeated call")
        try:
            out = json.loads(proc.stdout)
            meta = out["meta"]["agentMeta"]
            provider, name = self.model.split("/")
            if proc.returncode or meta["provider"] != provider or meta["model"].removeprefix(provider+"/") != name:
                raise ValueError
            reply = out["payloads"][0]["text"].strip()
            return json.loads(reply.removeprefix("```json").removesuffix("```"), object_pairs_hook=c.unique)
        except (KeyError, ValueError, IndexError, TypeError):
            diag = (proc.stderr + proc.stdout).lower()
            hints = [s for s in ["invalid config", "plugin not found", "unavailable", "unknown model",
                     "invalid api", "timeout", "denied", "not allowed", "401", "429", "wrong tool context"]
                     if s.encode() in diag]
            raise RuntimeError(f"OpenClaw did not return verified JSON: {proc.returncode}, {hints}") from None


@contextmanager
def agent(root, model, config):
    with tempfile.TemporaryDirectory(prefix="icg-") as tmp:
        with serve(socketserver.UnixStreamServer(str(Path(tmp)/"bridge"), Bridge)) as bridge:
            if model == "fixture":
                with serve(HTTPServer(("127.0.0.1", 0), Fixture)) as server:
                    server.step = 0
                    yield Agent(root, model, config, bridge, server.server_port)
            else:
                yield Agent(root, model, config, bridge, None)
