import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid


class ApiError(Exception):
    def __init__(self, message: str, code: str = "ERROR", status: int = 400, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.details = details or {}


class ApiClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8150", profile: str = "A", timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.profile = profile
        self.timeout = timeout
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        extra_headers: dict | None = None,
        raw_text: bool = False,
    ):
        url = f"{self.base_url}{path}"
        headers = {"X-Profile": self.profile}
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8")
                if raw_text:
                    return body
                return json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            code = exc.code
            exc.close()
            try:
                parsed = json.loads(raw)
                raise ApiError(
                    parsed.get("error", f"HTTP {code}"),
                    code=parsed.get("code", "HTTP_ERROR"),
                    status=code,
                    details=parsed,
                ) from None
            except json.JSONDecodeError:
                raise ApiError(raw or f"HTTP {code}", code="HTTP_ERROR", status=code) from None
        except urllib.error.URLError as exc:
            raise ApiError(f"Сервер недоступен: {exc.reason}", code="CONNECTION_ERROR", status=0) from exc

    def health(self) -> dict:
        return self._request("GET", "/health")

    def get_state(self, member: str = "M1", as_of_date: str = "") -> dict:
        params = {}
        if member:
            params["member"] = member
        if as_of_date:
            params["date"] = as_of_date
        qs = f"?{urllib.parse.urlencode(params)}" if params else ""
        return self._request("GET", f"/state{qs}")

    def preview(self, action: str, **payload) -> dict:
        body = {"action": action, **payload}
        return self._request("POST", "/preview", body)

    def command(self, action: str, command_id: str | None = None, extra_headers: dict | None = None, **payload) -> dict:
        body = {"action": action, "commandId": command_id or uuid.uuid4().hex, **payload}
        return self._request("POST", "/command", body, extra_headers=extra_headers)

    def get_report(self, code: str) -> str:
        qs = urllib.parse.urlencode({"code": code})
        return self._request("GET", f"/report?{qs}", raw_text=True)


class DraftStore:
    def __init__(self, path: str | None = None):
        if path is None:
            root = os.path.dirname(os.path.abspath(__file__))
            path = os.path.join(root, "buyer_drafts.json")
        self.path = path

    def load(self) -> list[dict]:
        if not os.path.exists(self.path):
            return []
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def save_all(self, drafts: list[dict]) -> None:
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(drafts, f, ensure_ascii=False, indent=2)

    def add(self, draft: dict) -> dict:
        drafts = self.load()
        item = {"draftId": draft.get("draftId") or uuid.uuid4().hex[:8], **draft}
        drafts.append(item)
        self.save_all(drafts)
        return item

    def remove(self, draft_id: str) -> None:
        drafts = [d for d in self.load() if d.get("draftId") != draft_id]
        self.save_all(drafts)
