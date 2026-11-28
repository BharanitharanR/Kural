from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4


class MemberRole(StrEnum):
    PARENT = "parent"
    SON = "son"
    DAUGHTER = "daughter"
    TRUSTED_CONTACT = "trusted_contact"


class Platform(StrEnum):
    ANDROID = "android"
    IOS = "ios"


class GuardianSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class Member:
    member_id: str
    family_id: str
    name: str
    role: MemberRole
    platform: Platform
    preferred_language: str
    push_token: str | None = None


@dataclass
class Family:
    family_id: str
    name: str
    members: dict[str, Member] = field(default_factory=dict)


@dataclass
class GuardianEvent:
    event_id: str
    family_id: str
    parent_member_id: str
    severity: GuardianSeverity
    category: str
    summary: str
    recommended_action: str
    source_type: str
    created_at: str


@dataclass
class FamilyMessage:
    message_id: str
    family_id: str
    sender_member_id: str
    recipient_member_id: str
    text: str
    created_at: str
    status: str = "queued"


class GuardianService:
    """
    Minimal in-memory coordination service for the first E2E.

    Persistence, authentication, push-provider integration and encryption
    are deliberately separate concerns and should replace these in-memory
    stores before production use.
    """

    def __init__(self) -> None:
        self.families: dict[str, Family] = {}
        self.messages: dict[str, FamilyMessage] = {}
        self.events: dict[str, GuardianEvent] = {}

    def create_family(self, name: str) -> Family:
        family = Family(family_id=f"fam_{uuid4().hex[:12]}", name=name)
        self.families[family.family_id] = family
        return family

    def add_member(
        self,
        family_id: str,
        name: str,
        role: MemberRole,
        platform: Platform,
        preferred_language: str,
    ) -> Member:
        family = self._family(family_id)
        member = Member(
            member_id=f"member_{uuid4().hex[:12]}",
            family_id=family_id,
            name=name,
            role=role,
            platform=platform,
            preferred_language=preferred_language,
        )
        family.members[member.member_id] = member
        return member

    def register_device(self, member_id: str, push_token: str) -> Member:
        member = self._member(member_id)
        member.push_token = push_token
        return member

    def send_message(
        self,
        family_id: str,
        sender_member_id: str,
        recipient_member_id: str,
        text: str,
    ) -> FamilyMessage:
        self._assert_member_family(family_id, sender_member_id)
        self._assert_member_family(family_id, recipient_member_id)
        message = FamilyMessage(
            message_id=f"msg_{uuid4().hex[:12]}",
            family_id=family_id,
            sender_member_id=sender_member_id,
            recipient_member_id=recipient_member_id,
            text=text,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self.messages[message.message_id] = message
        return message

    def create_guardian_event(
        self,
        family_id: str,
        parent_member_id: str,
        severity: GuardianSeverity,
        category: str,
        summary: str,
        recommended_action: str,
        source_type: str,
    ) -> GuardianEvent:
        self._assert_member_family(family_id, parent_member_id)
        event = GuardianEvent(
            event_id=f"event_{uuid4().hex[:12]}",
            family_id=family_id,
            parent_member_id=parent_member_id,
            severity=severity,
            category=category,
            summary=summary,
            recommended_action=recommended_action,
            source_type=source_type,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self.events[event.event_id] = event
        return event

    def list_events(self, family_id: str) -> list[GuardianEvent]:
        self._family(family_id)
        return [event for event in self.events.values() if event.family_id == family_id]

    def _family(self, family_id: str) -> Family:
        try:
            return self.families[family_id]
        except KeyError as exc:
            raise ValueError(f"Unknown family_id: {family_id}") from exc

    def _member(self, member_id: str) -> Member:
        for family in self.families.values():
            if member_id in family.members:
                return family.members[member_id]
        raise ValueError(f"Unknown member_id: {member_id}")

    def _assert_member_family(self, family_id: str, member_id: str) -> Member:
        family = self._family(family_id)
        try:
            return family.members[member_id]
        except KeyError as exc:
            raise ValueError(f"Member {member_id} does not belong to family {family_id}") from exc


guardian_service = GuardianService()
