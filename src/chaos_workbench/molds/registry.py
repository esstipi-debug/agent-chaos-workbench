"""Registry of built-in synthetic adversarial sector molds."""

from __future__ import annotations

from chaos_workbench.molds.claims_intake import ClaimsIntakeMold
from chaos_workbench.molds.dental_clinic import DentalClinicMold
from chaos_workbench.ports.protocols import MoldPluginPort

__all__ = ["get_mold", "list_mold_ids", "list_molds"]

_MOLD_FACTORIES: dict[str, type[DentalClinicMold] | type[ClaimsIntakeMold]] = {
    "dental-clinic-cl-v1": DentalClinicMold,
    "claims-intake-v1": ClaimsIntakeMold,
}


def list_mold_ids() -> tuple[str, ...]:
    """Return sorted registered mold IDs."""
    return tuple(sorted(_MOLD_FACTORIES.keys()))


def list_molds() -> tuple[MoldPluginPort, ...]:
    """Instantiate all registered sector molds."""
    return tuple(_MOLD_FACTORIES[mid]() for mid in list_mold_ids())


def get_mold(mold_id: str) -> MoldPluginPort:
    """Resolve a registered mold by ID or fail closed with KeyError."""
    factory = _MOLD_FACTORIES.get(mold_id)
    if factory is None:
        raise KeyError(f"Unknown mold_id {mold_id!r}; available: {list_mold_ids()}")
    return factory()
