"""Typed tool results, published to clients as output schemas."""

from typing_extensions import NotRequired, TypedDict


class Health(TypedDict):
    service: str
    status: str
    version: str
    publishing: str
    database_state: str
    database_path: str | None
    next_step: str


class Capability(TypedDict):
    required_scope: str | None
    available: bool
    reason: str


class Capabilities(TypedDict):
    provider: str
    authenticated: bool
    granted_scopes: list[str]
    capabilities: dict[str, Capability]


class ConnectionStatus(TypedDict):
    connected: bool
    granted_scope: NotRequired[str]
    reason: NotRequired[str]
    next_step: NotRequired[str]


class Profile(TypedDict):
    id: str
    name: str | None
    given_name: str | None
    family_name: str | None
    email: str | None
    picture: str | None


class Verification(TypedDict):
    connected: bool
    verified: bool
    provider: str
    message: str
    profile_id_present: NotRequired[bool]
    next_step: NotRequired[str]


class AuthorIdentity(TypedDict):
    available: bool
    identity_state: str
    reason_code: str
    reason: str
    ready_for_live_publish: bool
    status_code: NotRequired[int]
    endpoint_available: NotRequired[bool]


class Draft(TypedDict):
    id: str
    account_id: str
    content: str
    content_sha256: str
    status: str
    revision: int
    created_at: str
    updated_at: str


class DraftList(TypedDict):
    drafts: list[Draft]
    count: int


class DeletedDraft(TypedDict):
    deleted: bool
    draft_id: str


class Approval(TypedDict):
    id: str
    account_id: str
    draft_id: str
    draft_revision: int
    content_snapshot: str
    content_hash: str
    status: str
    created_at: str
    expires_at: str
    decided_at: str | None
    consumed_at: str | None
    canonical_payload: str | None
    payload_sha256: str | None
    next_step: str


class Preview(TypedDict):
    commentary: str
    visibility: str
    feed_distribution: str


class PublishPreview(TypedDict):
    dry_run: bool
    ready_for_live_publish: bool
    approval_id: str
    draft_id: str
    draft_revision: int
    content_sha256: str
    payload_sha256: str
    account_id: str
    preview: Preview
    message: str


class PreparedPost(TypedDict):
    published: bool
    draft_id: str
    draft_revision: int
    content_sha256: str
    text: str
    character_count: int
    utf16_length: int
    character_limit: int
    within_limit: bool
    within_utf16_limit: bool
    warnings: list[str]
    publish_steps: list[str]
    message: str
