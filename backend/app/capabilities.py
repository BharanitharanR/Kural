from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol


class CapabilityType(StrEnum):
    DEVICE = "device"
    API = "api"
    HUMAN_API = "human_api"
    KURAL = "kural"
    MISSION = "mission"


@dataclass(frozen=True)
class CapabilityManifest:
    id: str
    name: str
    description: str
    version: str
    type: CapabilityType
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    permissions: tuple[str, ...] = ()
    requires_confirmation: bool = False
    supports_verification: bool = False


class Capability(Protocol):
    manifest: CapabilityManifest

    async def execute(self, arguments: dict[str, Any]) -> dict[str, Any]:
        ...


class CapabilityRegistry:
    """Runtime registry for extensible Kural capabilities.

    The registry intentionally knows only capability contracts. Domain execution
    stays inside adapters, so adding a capability does not require modifying
    the voice runtime.
    """

    def __init__(self) -> None:
        self._capabilities: dict[str, CapabilityManifest] = {}

    def register(self, manifest: CapabilityManifest) -> None:
        if not manifest.id.strip():
            raise ValueError("Capability id cannot be empty")
        if manifest.id in self._capabilities:
            raise ValueError(f"Capability already registered: {manifest.id}")
        self._capabilities[manifest.id] = manifest

    def get(self, capability_id: str) -> CapabilityManifest | None:
        return self._capabilities.get(capability_id)

    def list(self) -> list[CapabilityManifest]:
        return sorted(self._capabilities.values(), key=lambda item: item.id)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "id": item.id,
                "name": item.name,
                "description": item.description,
                "version": item.version,
                "type": item.type.value,
                "input_schema": item.input_schema,
                "output_schema": item.output_schema,
                "permissions": list(item.permissions),
                "requires_confirmation": item.requires_confirmation,
                "supports_verification": item.supports_verification,
            }
            for item in self.list()
        ]


def build_default_registry() -> CapabilityRegistry:
    registry = CapabilityRegistry()

    registry.register(
        CapabilityManifest(
            id="camera.capture_photo",
            name="Capture photo",
            description="Capture a photo with the device camera.",
            version="1.0.0",
            type=CapabilityType.DEVICE,
            input_schema={"type": "object", "properties": {"purpose": {"type": "string"}}},
            output_schema={"type": "object", "properties": {"photo_source": {"type": "string"}}},
            permissions=("camera",),
        )
    )
    registry.register(
        CapabilityManifest(
            id="communication.send_photo",
            name="Send photo",
            description="Send a captured photo to a resolved relationship.",
            version="1.0.0",
            type=CapabilityType.DEVICE,
            input_schema={
                "type": "object",
                "required": ["recipient_relationship", "photo_source"],
                "properties": {
                    "recipient_relationship": {"type": "string"},
                    "photo_source": {"type": "string"},
                },
            },
            output_schema={"type": "object", "properties": {"status": {"type": "string"}}},
            permissions=("contacts", "messaging"),
            requires_confirmation=True,
            supports_verification=True,
        )
    )
    registry.register(
        CapabilityManifest(
            id="productivity.create_reminder",
            name="Create reminder",
            description="Create a reminder on the user's device.",
            version="1.0.0",
            type=CapabilityType.DEVICE,
            input_schema={"type": "object"},
            output_schema={"type": "object", "properties": {"status": {"type": "string"}}},
            permissions=("reminders",),
            requires_confirmation=True,
            supports_verification=True,
        )
    )
    registry.register(
        CapabilityManifest(
            id="navigation.navigate",
            name="Navigate",
            description="Start navigation to a requested destination.",
            version="1.0.0",
            type=CapabilityType.DEVICE,
            input_schema={"type": "object", "required": ["destination"]},
            output_schema={"type": "object", "properties": {"status": {"type": "string"}}},
            permissions=("location",),
            requires_confirmation=True,
        )
    )
    registry.register(
        CapabilityManifest(
            id="human_api.service_provider",
            name="Human API service provider",
            description="Contact a human or service that does not expose a software API, extract structured information, and return it for user approval.",
            version="1.0.0",
            type=CapabilityType.HUMAN_API,
            input_schema={
                "type": "object",
                "required": ["goal", "location"],
                "properties": {
                    "goal": {"type": "string"},
                    "location": {"type": "object"},
                    "deadline": {"type": "string"},
                },
            },
            output_schema={
                "type": "object",
                "properties": {
                    "provider": {"type": "string"},
                    "availability": {"type": "string"},
                    "visit_charge": {"type": "number"},
                    "conditions": {"type": "array"},
                },
            },
            permissions=("phone",),
            requires_confirmation=True,
            supports_verification=True,
        )
    )

    return registry
