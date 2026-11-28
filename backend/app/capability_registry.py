from functools import lru_cache

from .capabilities import CapabilityRegistry, build_default_registry


@lru_cache
def get_capability_registry() -> CapabilityRegistry:
    return build_default_registry()
