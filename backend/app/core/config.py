import os

from pydantic import BaseModel, ConfigDict


class Settings(BaseModel):
    """OS Kernel MVP defaults for the phase-1 backend."""

    model_config = ConfigDict(extra="forbid")

    app_name: str = "Wenda OS"
    version: str = "1.0.0-rc.2"
    deployment_profile: str = os.environ.get("WENDA_OS_PROFILE", "local")
    host: str = os.environ.get("WENDA_OS_HOST", "127.0.0.1")
    port: int = int(os.environ.get("WENDA_OS_PORT", "18080"))
    log_level: str = os.environ.get("WENDA_OS_LOG_LEVEL", "INFO")
    default_knowledge_base_id: str = "kb_default"
    default_max_iterations: int = 5
    default_grounding_threshold: float = 0.6
    openai_compatible_base_url: str = "http://127.0.0.1:8000/v1"
    ollama_base_url: str = "http://127.0.0.1:11434"
    graph_db_path: str = os.environ.get("WENDA_OS_GRAPH_DB_PATH", "/tmp/wenda_os_phase2_graph.sqlite3")
    state_db_path: str = os.environ.get("WENDA_OS_STATE_DB_PATH", "data/wenda_os.sqlite3")
    backup_dir: str = os.environ.get("WENDA_OS_BACKUP_DIR", "data/backups")

    @property
    def phase1(self) -> bool:
        return self.deployment_profile == "phase1"


settings = Settings()
