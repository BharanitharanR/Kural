# Kural Guardian API

Initial backend contract for the parent Android Guardian app and the son's iPhone companion.

## Principles

- Parent device is Android.
- Son/family companion is iPhone.
- Backend is the coordination layer, not a trusted executor of device actions.
- AI can classify/explain risk, but deterministic safety policy decides allowed escalation/actions.
- Do not store message content longer than necessary for the MVP.
- High-risk financial actions are never performed by Kural.

## Family

### POST /v1/families

Create a family.

Request:
```json
{
  "name": "Bharani Family",
  "owner_user_id": "user_123"
}
```

Response:
```json
{
  "family_id": "fam_123"
}
```

### POST /v1/families/{family_id}/members

Pair/add a member.

Request:
```json
{
  "name": "Amma",
  "role": "parent",
  "platform": "android",
  "preferred_language": "ta-IN"
}
```

Roles: `parent`, `son`, `daughter`, `trusted_contact`.

Platforms: `android`, `ios`.

## Family messaging

### POST /v1/families/{family_id}/messages

Send a Kural family message.

Request:
```json
{
  "sender_member_id": "member_son",
  "recipient_member_id": "member_mom",
  "text": "I'll be home by 7."
}
```

Response:
```json
{
  "message_id": "msg_123",
  "status": "queued"
}
```

The parent Android app is responsible for receiving the push, presenting the message, and speaking it using the parent's configured language/voice.

## Guardian events

### POST /v1/guardian/events

Create a safety event from a parent device.

Request:
```json
{
  "family_id": "fam_123",
  "parent_member_id": "member_mom",
  "severity": "high",
  "category": "digital_arrest",
  "summary": "Message claims the recipient is under digital arrest and requests immediate action.",
  "recommended_action": "Do not send money or share credentials. Contact a trusted family member.",
  "source_type": "message"
}
```

Categories initially include:
- `digital_arrest`
- `bank_kyc`
- `upi`
- `otp`
- `impersonation`
- `remote_access`
- `investment`
- `job`
- `parcel_customs`
- `family_impersonation`
- `other_suspicious`

### GET /v1/families/{family_id}/guardian-events

Return recent guardian events for trusted family members.

## Device push

Backend maintains a device push token for each paired device.

### POST /v1/devices/register

Request:
```json
{
  "member_id": "member_mom",
  "platform": "android",
  "push_token": "..."
}
```

The backend uses the platform push service to notify devices. Android uses FCM. iOS companion uses APNs.

## Safety boundary

The backend must not:
- transfer money
- approve UPI requests
- expose OTPs/PINs
- install applications
- make irreversible financial decisions

The backend may:
- deliver family messages
- deliver Guardian alerts
- store minimal incident metadata
- request the parent app to show a warning
- route the user toward trusted family or official reporting channels.

## First E2E target

iPhone son -> POST family message -> backend -> Android parent push -> parent Kural speaks message.

Parent Android -> Guardian event -> backend -> iPhone son push -> son sees alert and can call parent.
