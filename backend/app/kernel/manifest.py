from typing import List

from backend.app.schemas.compatibility import CompatibilityAdapter
from backend.app.schemas.evaluation import EvalCase
from backend.app.schemas.kernel import OSManifest
from backend.app.kernel.facade import (
    default_compatibility_adapters,
    default_eval_cases,
)


def build_os_manifest() -> OSManifest:
    from backend.app.kernel.facade import KernelFacade

    return KernelFacade().manifest()


def build_default_compatibility_adapters() -> List[CompatibilityAdapter]:
    return default_compatibility_adapters()


def build_default_eval_cases() -> List[EvalCase]:
    return default_eval_cases()
