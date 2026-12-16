from threading import RLock
from typing import Dict, List, Optional

from backend.app.core.errors import WendaNextError
from backend.app.schemas.skill import SkillEvalRun, SkillPackage, SkillVersion
from backend.app.storage.persistent_store import SQLiteStateStore


class SkillStore:
    def __init__(self, persistent_store: Optional[SQLiteStateStore] = None) -> None:
        self._skills: Dict[str, SkillPackage] = {}
        self._versions: Dict[str, SkillVersion] = {}
        self._versions_by_skill: Dict[str, List[str]] = {}
        self._eval_runs: Dict[str, SkillEvalRun] = {}
        self._eval_runs_by_skill: Dict[str, List[str]] = {}
        self.persistent_store = persistent_store
        self._lock = RLock()

    def add(self, skill: SkillPackage) -> SkillPackage:
        with self._lock:
            if skill.skill_id in self._skills:
                raise WendaNextError("skill package already exists")
            self._skills[skill.skill_id] = skill
        self._persist_skill(skill)
        return skill

    def update(self, skill: SkillPackage) -> SkillPackage:
        with self._lock:
            if skill.skill_id not in self._skills:
                raise WendaNextError("skill package not found")
            self._skills[skill.skill_id] = skill
        self._persist_skill(skill)
        return skill

    def get(self, skill_id: str) -> Optional[SkillPackage]:
        with self._lock:
            return self._skills.get(skill_id)

    def list(self) -> List[SkillPackage]:
        with self._lock:
            skills = list(self._skills.values())
        return sorted(skills, key=lambda item: item.created_at)

    def add_version(self, version: SkillVersion) -> SkillVersion:
        with self._lock:
            if version.skill_version_id in self._versions:
                raise WendaNextError("skill version already exists")
            self._versions[version.skill_version_id] = version
            self._versions_by_skill.setdefault(version.skill_id, []).append(version.skill_version_id)
        if self.persistent_store is not None:
            self.persistent_store.save_model(
                "skill_version",
                version.skill_version_id,
                version,
                status=version.action,
                workspace_id=version.snapshot.workspace_id,
                project_id=version.snapshot.project_id,
            )
        return version

    def get_version(self, skill_version_id: str) -> Optional[SkillVersion]:
        with self._lock:
            return self._versions.get(skill_version_id)

    def list_versions(self, skill_id: str) -> List[SkillVersion]:
        with self._lock:
            version_ids = list(self._versions_by_skill.get(skill_id, []))
            versions = [self._versions[version_id] for version_id in version_ids]
        return sorted(versions, key=lambda item: item.created_at)

    def add_eval_run(self, eval_run: SkillEvalRun) -> SkillEvalRun:
        with self._lock:
            if eval_run.skill_eval_run_id in self._eval_runs:
                raise WendaNextError("skill eval run already exists")
            self._eval_runs[eval_run.skill_eval_run_id] = eval_run
            self._eval_runs_by_skill.setdefault(eval_run.skill_id, []).append(eval_run.skill_eval_run_id)
        if self.persistent_store is not None:
            self.persistent_store.save_model(
                "skill_eval_run",
                eval_run.skill_eval_run_id,
                eval_run,
                status="passed" if eval_run.result.passed else "failed",
            )
        return eval_run

    def list_eval_runs(self, skill_id: str) -> List[SkillEvalRun]:
        with self._lock:
            eval_run_ids = list(self._eval_runs_by_skill.get(skill_id, []))
            eval_runs = [self._eval_runs[eval_run_id] for eval_run_id in eval_run_ids]
        return sorted(eval_runs, key=lambda item: item.created_at)

    def latest_eval_run(self, skill_id: str) -> Optional[SkillEvalRun]:
        eval_runs = self.list_eval_runs(skill_id)
        return eval_runs[-1] if eval_runs else None

    def _persist_skill(self, skill: SkillPackage) -> None:
        if self.persistent_store is not None:
            self.persistent_store.save_model(
                "skill",
                skill.skill_id,
                skill,
                status=skill.status,
                workspace_id=skill.workspace_id,
                project_id=skill.project_id,
            )
