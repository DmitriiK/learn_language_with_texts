"""Minimal Azure OpenAI Responses API client with strict JSON output, retries and disk cache."""
import hashlib
import json
import os
import random
import threading
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODEL = "gpt-6.1-terra"


class LLM:
    def __init__(self, cache_dir: Path, model: str | None = None, effort: str = "low"):
        self.url = os.environ["AZURE_LLM_ENDPOINT"].strip()
        self.key = os.environ["AZURE_LLM_KEY"].strip()
        self.model = model or os.getenv("AZURE_LLM_MODEL", DEFAULT_MODEL)
        self.effort = effort
        self.cache_dir = cache_dir
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.client = httpx.Client(timeout=300)
        self.usage = {"calls": 0, "cached": 0, "input_tokens": 0, "output_tokens": 0}
        self._lock = threading.Lock()

    def ask(self, system: str, user: str, schema: dict) -> dict:
        body = {
            "model": self.model,
            "instructions": system,
            "input": user,
            "reasoning": {"effort": self.effort},
            "text": {"format": {"type": "json_schema", "name": "result", "strict": True, "schema": schema}},
        }
        key = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        cache_file = self.cache_dir / f"{key}.json"
        if cache_file.exists():
            with self._lock:
                self.usage["cached"] += 1
            return json.loads(cache_file.read_text(encoding="utf-8"))
        response = self._post(body)
        if response.get("status") != "completed":
            raise RuntimeError(f"LLM response not completed: {response.get('incomplete_details')}")
        text = "".join(c["text"] for item in response["output"] if item["type"] == "message"
                       for c in item["content"] if c["type"] == "output_text")
        result = json.loads(text)
        tmp = cache_file.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cache_file)
        with self._lock:
            self.usage["calls"] += 1
            for name in ("input_tokens", "output_tokens"):
                self.usage[name] += response["usage"][name]
        return result

    def _post(self, body: dict, attempts: int = 6) -> dict:
        for attempt in range(attempts):
            try:
                r = self.client.post(self.url, json=body, headers={"api-key": self.key})
                if r.status_code == 200:
                    return r.json()
                if r.status_code != 429 and r.status_code < 500:
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:500]}")
                error = f"HTTP {r.status_code}"
                delay = float(r.headers.get("retry-after", 0))
            except httpx.TransportError as e:
                error, delay = repr(e), 0
            if attempt < attempts - 1:
                time.sleep(max(delay, 2 ** attempt) + random.random())
        raise RuntimeError(f"LLM request failed after {attempts} attempts: {error}")
