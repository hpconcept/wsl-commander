"""Validated, shell-free arguments for creating a persistent WSL container."""

import re
from dataclasses import dataclass, field

_IMAGE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._/@:-]*$")
_NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")
_ENV_KEY = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


@dataclass
class ContainerCreateSpec:
    image: str
    name: str = ""
    start: bool = True
    ports: list[str] = field(default_factory=list)
    volumes: list[str] = field(default_factory=list)
    environment: list[str] = field(default_factory=list)

    def arguments(self) -> list[str]:
        image = self.image.strip()
        name = self.name.strip()
        if not image or not _IMAGE.fullmatch(image) or image.endswith(("/", ":", "@")):
            raise ValueError(
                "Enter a valid image reference (for example, nginx:latest)."
            )
        if name and not _NAME.fullmatch(name):
            raise ValueError("Container name may contain letters, numbers, _, . and -.")
        args = ["run", "--detach"] if self.start else ["create"]
        if name:
            args += ["--name", name]
        for entry in self.ports:
            port = entry.strip()
            match = re.fullmatch(r"(\d{1,5}):(\d{1,5})(?:/(tcp|udp))?", port)
            if not match or any(not 1 <= int(p) <= 65535 for p in match.groups()[:2]):
                raise ValueError("Ports must be HOST:CONTAINER[/tcp|udp], 1–65535.")
            args += ["--publish", port]
        for entry in self.volumes:
            volume = entry.strip()
            if not volume or ":" not in volume or volume.startswith("-"):
                raise ValueError("Volumes must be SOURCE:DESTINATION.")
            args += ["--volume", volume]
        for env in self.environment:
            key, sep, _ = env.partition("=")
            if not sep or not _ENV_KEY.fullmatch(key):
                raise ValueError("Environment entries must be KEY=value.")
            args += ["--env", env]
        return [*args, image]
