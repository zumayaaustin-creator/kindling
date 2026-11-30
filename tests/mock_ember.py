"""A stand-in for the Meta Model API, used only by the tests.

It speaks the same Chat Completions shape so the whole app can be tested
end to end without spending credits. Nothing here is shown in the app.
"""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REQUESTS: list[dict] = []
USAGE = {"prompt_tokens": 1200, "completion_tokens": 300, "total_tokens": 1500,
         "completion_tokens_details": {"reasoning_tokens": 120}}


def _text_of(msg) -> str:
    c = msg.get("content")
    if isinstance(c, list):
        return " ".join(p.get("text", "") for p in c if p.get("type") == "text")
    return c or ""


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        REQUESTS.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        msgs = body["messages"]
        if body.get("response_format"):
            user = _text_of(msgs[-1])
            has_image = any(p.get("type") == "image_url" for p in msgs[-1]["content"])
            words = re.search(r'"""\n(.*)\n"""', user, re.S)
            text = words.group(1) if words else ""
            data = {
                "title": "Tamales at Christmas" if "tamale" in text.lower() else "A family memory",
                "kind": "recipe" if "tamale" in text.lower() else "story",
                "summary": text[:80],
                "era": "1960s" if "1962" in text else "",
                "people": [{"name": "Grandma Lupe", "relation": "grandmother"}] if "Lupe" in text else [],
                "places": [],
                "tags": ["christmas", "tamales"] if "tamale" in text.lower() else ["story"],
                "transcription": "2 cups masa harina" if has_image else "",
                "follow_up_questions": ["Who taught her?", "How many did she make?", "What filling was best?"],
            }
            reply = {"role": "assistant", "content": json.dumps(data)}
        elif body.get("tools") and not any(m["role"] == "tool" for m in msgs):
            ids = re.findall(r'"id": (\d+)', _text_of(msgs[-1]))
            call = ({"name": "read_entry", "arguments": json.dumps({"id": int(ids[0])})} if ids
                    else {"name": "search_archive", "arguments": json.dumps({"query": "anything"})})
            reply = {"role": "assistant", "content": "",
                     "tool_calls": [{"id": "call_1", "type": "function", "function": call}]}
        else:
            tool_msgs = [m for m in msgs if m["role"] == "tool"]
            ids = re.findall(r'"id": (\d+)', tool_msgs[-1]["content"]) if tool_msgs else []
            answer = (f"Grandma Lupe soaked the husks overnight [#{ids[0]}]." if ids
                      else "The archive doesn't say yet. Ask Grandma Lupe.")
            reply = {"role": "assistant", "content": answer}
        out = json.dumps({"id": "chatcmpl-test", "model": body["model"],
                          "choices": [{"index": 0, "message": reply, "finish_reason": "stop"}],
                          "usage": USAGE}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def start() -> tuple[ThreadingHTTPServer, str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Mock)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"
