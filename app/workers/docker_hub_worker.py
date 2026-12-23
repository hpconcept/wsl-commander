"""Optional public Docker Hub discovery; never required for container creation."""

import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from PyQt6.QtCore import QThread, pyqtSignal


def _get_json(url: str) -> dict:
    request = Request(url, headers={"User-Agent": "WSLCommander/1.0"})
    with urlopen(request, timeout=8) as response:
        return json.load(response)


class DockerHubWorker(QThread):
    result = pyqtSignal(str, list)  # query or repository, results
    error = pyqtSignal(str)

    def __init__(self, query: str, *, tags: bool = False, parent=None):
        super().__init__(parent)
        self.query = query
        self.tags = tags

    def run(self):
        try:
            if self.tags:
                namespace, _, repository = self.query.partition("/")
                if not repository:
                    namespace, repository = "library", namespace
                url = (
                    "https://hub.docker.com/v2/repositories/"
                    f"{quote(namespace, safe='')}/{quote(repository, safe='')}/tags/"
                    "?page_size=30"
                )
                data = _get_json(url)
                results = [
                    item["name"]
                    for item in data.get("results", [])
                    if item.get("tag_status") == "active" and item.get("name")
                ]
            else:
                url = "https://hub.docker.com/v2/search/repositories/?" + urlencode(
                    {"query": self.query, "page_size": 20}
                )
                data = _get_json(url)
                results = [
                    item
                    for item in data.get("results", [])
                    if isinstance(item, dict) and item.get("repo_name")
                ]
            self.result.emit(self.query, results)
        except (
            HTTPError,
            URLError,
            TimeoutError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
        ):
            self.error.emit(
                "Docker Hub is unavailable. Local images and manual entry still work."
            )
