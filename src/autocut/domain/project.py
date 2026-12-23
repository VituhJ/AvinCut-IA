from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from .edit_plan import EditPlan, new_id
from .media import MediaInfo
from .presets import EditSettings

PROJECT_VERSION = 1


@dataclass
class Project:
    name: str
    media: MediaInfo | None = None
    settings: EditSettings = field(default_factory=EditSettings)
    plans: list[EditPlan] = field(default_factory=list)
    active: str = ""                     # id do plano aberto
    report: dict = field(default_factory=dict)
    id: str = field(default_factory=new_id)
    created: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

    def plan(self) -> EditPlan | None:
        return next((p for p in self.plans if p.id == self.active), self.plans[0] if self.plans else None)

    def to_dict(self) -> dict:
        return {"app": "autocut", "version": PROJECT_VERSION, "id": self.id, "name": self.name,
                "created": self.created, "media": self.media.to_dict() if self.media else None,
                "settings": self.settings.to_dict(), "plans": [p.to_dict() for p in self.plans],
                "active": self.active, "report": self.report}

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        if d.get("app") != "autocut" or int(d.get("version", 0)) != PROJECT_VERSION:
            raise ValueError("Projeto incompatível com esta versão")
        return cls(name=str(d["name"]), media=MediaInfo.from_dict(d["media"]) if d.get("media") else None,
                   settings=EditSettings.from_dict(d.get("settings", {})),
                   plans=[EditPlan.from_dict(p) for p in d.get("plans", [])],
                   active=d.get("active", ""), report=d.get("report", {}), id=d["id"],
                   created=d.get("created", ""))
