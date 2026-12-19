"""Microsoft Graph access: one SharePoint document library.

Only what the app and the jobs need — resolve the site and its drive, list,
download and upload files. Every path that reaches Graph is normalised and
percent-encoded here so callers can pass human names (including Japanese ones).
"""

from __future__ import annotations

import logging
import time
from urllib.parse import quote, unquote, urlparse

import requests

logger = logging.getLogger(__name__)

DRIVE_NAMES = ("Documents", "Shared Documents")
SIMPLE_UPLOAD_LIMIT = 4 * 1024 * 1024
UPLOAD_CHUNK = 4 * 1024 * 1024
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class GraphError(RuntimeError):
    """A Graph call failed. The response body is logged, never shown to users."""


def join_path(*parts: str) -> str:
    return "/".join(str(part).strip("/") for part in parts if str(part).strip("/"))


def normalize_path(
    path: str,
    site_relative_path: str = "",
    project_root: str = "Shared Documents",
) -> str:
    """Return a path relative to the document library root.

    Accepts a full URL, a site-relative path, or a library path, with or without
    the ``Shared Documents`` prefix. The result has no leading or trailing slash
    and is safe to feed to :func:`quote_path`.
    """
    value = (path or "").strip().replace("\\", "/")
    if value.lower().startswith(("http://", "https://")):
        value = unquote(urlparse(value).path)

    site_prefix = "/" + (site_relative_path or "").strip("/")
    if site_prefix != "/" and value.lower().startswith(site_prefix.lower()):
        value = value[len(site_prefix) :]
    value = value.lstrip("/")

    lowered = value.lower()
    if lowered.startswith("sites/"):
        parts = value.split("/", 2)
        if len(parts) == 3:
            value = parts[2]

    for root_name in (project_root, "Shared Documents", "Documents"):
        root = (root_name or "").strip("/")
        if not root:
            continue
        lowered = value.lower()
        if lowered == root.lower():
            return ""
        if lowered.startswith(root.lower() + "/"):
            value = value[len(root) + 1 :]
            break
    return value.strip("/")


def quote_path(path: str) -> str:
    """Percent-encode each segment of an already-normalised path."""
    return "/".join(quote(segment, safe="") for segment in path.split("/") if segment)


def user_folder(username: str, leaf: str) -> str:
    """Per-user folder, relative to the library root."""
    return join_path("Users", username, leaf)


class GraphClient:
    """Minimal Graph client with a cached token and bounded retries."""

    def __init__(
        self,
        *,
        tenant_id: str,
        client_id: str,
        client_secret: str,
        hostname: str,
        site_name: str,
        site_relative_path: str = "",
        project_root: str = "Shared Documents",
        api_base: str = "https://graph.microsoft.com/v1.0",
        timeout: float = 60.0,
        verify: bool | str = True,
        session: requests.Session | None = None,
        sleep=time.sleep,
    ) -> None:
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.client_secret = client_secret
        self.hostname = hostname
        self.site_name = site_name
        self.site_relative_path = site_relative_path
        self.project_root = project_root
        self.api_base = api_base.rstrip("/")
        self.timeout = timeout
        self.verify = verify
        self._session = session or requests.Session()
        self._sleep = sleep
        self._token: str | None = None
        self._token_expiry: float = 0.0
        self._site_id: str | None = None
        self._drive_id: str | None = None

    # -- authentication ---------------------------------------------------
    def token(self) -> str:
        """App-only token, cached until shortly before expiry."""
        now = time.time()
        if self._token and now < self._token_expiry - 60:
            return self._token
        import msal

        app = msal.ConfidentialClientApplication(
            self.client_id,
            authority=f"https://login.microsoftonline.com/{self.tenant_id}",
            client_credential=self.client_secret,
        )
        result = app.acquire_token_for_client(scopes=["https://graph.microsoft.com/.default"])
        token = (result or {}).get("access_token")
        if not token:
            error = (result or {}).get("error_description", "no access token returned")
            raise GraphError(f"could not acquire a Graph token: {error}")
        self._token = token
        self._token_expiry = now + float((result or {}).get("expires_in", 3600))
        return token

    # -- HTTP -------------------------------------------------------------
    def _request(self, method: str, url: str, **kwargs) -> requests.Response:
        headers = dict(kwargs.pop("headers", {}))
        headers["Authorization"] = f"Bearer {self.token()}"
        last_error: Exception = GraphError(f"Graph {method} {url} failed")
        for attempt in range(3):
            try:
                response = self._session.request(
                    method,
                    url,
                    headers=headers,
                    timeout=self.timeout,
                    verify=self.verify,
                    **kwargs,
                )
            except requests.RequestException as exc:
                last_error = exc
            else:
                if response.status_code < 400:
                    return response
                if response.status_code not in RETRY_STATUS or attempt == 2:
                    logger.error(
                        "Graph %s %s failed: %s %s",
                        method,
                        url,
                        response.status_code,
                        response.text[:500],
                    )
                    raise GraphError(f"Graph {method} {url} returned {response.status_code}")
                last_error = GraphError(f"Graph {method} {url} returned {response.status_code}")
            self._sleep(2**attempt)
        raise GraphError(f"Graph {method} {url} failed") from last_error

    def _json(self, url: str) -> dict:
        return self._request("GET", url).json()

    # -- site and drive ---------------------------------------------------
    def site_id(self) -> str:
        if self._site_id:
            return self._site_id
        site = quote(self.site_name, safe="")
        data = self._json(f"{self.api_base}/sites/{self.hostname}:/sites/{site}")
        site_id = data.get("id")
        if not site_id:
            raise GraphError("the configured site could not be resolved")
        self._site_id = site_id
        return site_id

    def drive_id(self) -> str:
        """The library named ``Documents``/``Shared Documents`` — never index 0."""
        if self._drive_id:
            return self._drive_id
        data = self._json(f"{self.api_base}/sites/{self.site_id()}/drives")
        for drive in data.get("value", []):
            if (drive.get("name") or "").casefold() in {name.casefold() for name in DRIVE_NAMES}:
                drive_id = str(drive["id"])
                self._drive_id = drive_id
                return drive_id
        raise GraphError("no Documents / Shared Documents library found on the site")

    def _drive_url(self) -> str:
        return f"{self.api_base}/drives/{self.drive_id()}"

    def _relative(self, path: str) -> str:
        return normalize_path(path, self.site_relative_path, self.project_root)

    # -- operations -------------------------------------------------------
    def list_files(self, folder: str) -> list[str]:
        """Names of files (not subfolders) directly inside ``folder``."""
        relative = quote_path(self._relative(folder))
        if not relative:
            raise GraphError("list_files needs a folder")
        url = f"{self._drive_url()}/root:/{relative}:/children"
        names: list[str] = []
        while url:
            data = self._json(url)
            for item in data.get("value", []):
                if "file" in item and item.get("name"):
                    names.append(item["name"])
            url = data.get("@odata.nextLink") or ""
        return sorted(names, key=str.casefold)

    def download(self, path: str) -> bytes:
        relative = quote_path(self._relative(path))
        if not relative:
            raise GraphError("download needs a file path")
        response = self._request("GET", f"{self._drive_url()}/root:/{relative}:/content")
        return response.content

    def upload(self, folder: str, filename: str, data: bytes) -> None:
        """Upload ``data`` as ``folder/filename`` (simple PUT, or a session >4 MB)."""
        if not filename or "/" in filename or "\\" in filename:
            raise GraphError("invalid file name")
        relative = quote_path(join_path(self._relative(folder), filename))
        url = f"{self._drive_url()}/root:/{relative}:/content"
        if len(data) <= SIMPLE_UPLOAD_LIMIT:
            self._request(
                "PUT",
                url,
                data=data,
                headers={"Content-Type": "application/octet-stream"},
            )
            return

        session_url = f"{self._drive_url()}/root:/{relative}:/createUploadSession"
        session_data = self._request(
            "POST",
            session_url,
            json={"item": {"@microsoft.graph.conflictBehavior": "replace"}},
        ).json()
        upload_url = session_data.get("uploadUrl")
        if not upload_url:
            raise GraphError("Graph did not return an upload URL")
        self._upload_chunks(upload_url, data)

    def _upload_chunks(self, upload_url: str, data: bytes) -> None:
        total = len(data)
        for start in range(0, total, UPLOAD_CHUNK):
            end = min(start + UPLOAD_CHUNK, total) - 1
            chunk = data[start : end + 1]
            headers = {
                "Content-Length": str(len(chunk)),
                "Content-Range": f"bytes {start}-{end}/{total}",
            }
            for attempt in range(3):
                response = requests.put(
                    upload_url,
                    data=chunk,
                    headers=headers,
                    timeout=self.timeout,
                    verify=self.verify,
                )
                if response.status_code in (200, 201, 202):
                    break
                if response.status_code not in RETRY_STATUS or attempt == 2:
                    logger.error(
                        "Graph upload chunk failed: %s %s",
                        response.status_code,
                        response.text[:500],
                    )
                    raise GraphError(f"Graph upload returned {response.status_code}")
                self._sleep(2**attempt)
