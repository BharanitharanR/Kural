# Kural OS

**The communication reimagined for New India.**

Kural is an operating system for how people communicate with the world.

Instead of making people learn apps, menus, forms, and fragmented services, Kural starts with **intent**:

> **Tell Kural what you want. Kural figures out who, what, how, and follows through.**

Kural is voice-first, relationship-aware, and designed around communication as an action rather than a screen.

Traditional operating systems manage CPU, memory, files, applications, and hardware.

**Kural OS manages intent, relationships, communication, missions, policy, memory, and follow-through.**

## Why Kural OS?

India already has phones, apps, UPI, maps, messaging, marketplaces, and thousands of digital services.

The problem is not that India lacks digital infrastructure.

The problem is that **people still have to navigate that infrastructure.**

A person should not need to know:

- which app to open
- which service has the right provider
- which language to use
- which button to press
- whether a person has an API
- how to follow up when the first attempt fails

Kural changes the interaction model:

```
Traditional

Person
  ↓
App
  ↓
Menu
  ↓
Form
  ↓
Service
  ↓
Follow-up by person


Kural OS

Person
  ↓
Intent
  ↓
Kural OS
  ↓
Communication
  ↓
Action
  ↓
Verification
  ↓
Result
```

**Apps were designed around what computers can do. Kural is designed around what people want done.**

---

## Run the no-key demo

Kural opens directly into an interactive demo. No `.env` file or API key is needed to view the main screen and explore sample missions. Sample cab, food, parking, local-service and family missions use illustrative data only. They do not contact real providers, place calls, book rides, order food or make payments.

```bash
docker compose up --build
```

Open http://localhost:8000. Type a request or choose a sample mission. Browser speech recognition is available where the browser supports it. Live Gemini voice is optional and can be configured later in Settings. The MemBannk sidecar is optional and can be started separately with `docker compose --profile memory up --build`.

# Three Use Cases

## 1. Connect people to people

### "Check on Amma."

Imagine a son living away from home.

He says:

> **"Kural, check on Amma every evening around 7. If she doesn't answer, try again after 15 minutes. If she still doesn't answer, call my uncle. If nobody answers, let me know."**

Kural doesn't create a reminder and forget about it.

It creates a communication mission.

```
Son
 │
 │ "Check on Amma"
 ▼
Kural OS
 │
 ├── Call Amma
 │
 ├── No answer
 │
 ├── Retry after 15 minutes
 │
 ├── No answer
 │
 ├── Call Uncle
 │
 └── Report result to Son
```

The important part is not the phone call.

The important part is **follow-through**.

Kural understands:

- who Amma is
- the relationship between them
- when the mission should happen
- what to do when communication fails
- who to contact next
- when the user needs to know

Kural turns a simple sentence into an ongoing communication mission.

---

## 2. Keep communicating when communication becomes difficult

### "Find my son."

A father is worried about his son who has gone trekking in an area with poor connectivity.

The son is stranded.

The father says:

> **"Find my son."**

Kural does not simply try one phone call and report failure.

It works through the available communication paths.

```
Father
  │
  │ "Find my son"
  ▼
KURAL OS
  │
  ├── Check last known location
  │
  ├── Check connectivity
  │
  ├── Try phone
  │
  ├── Try message
  │
  ├── Check known contacts
  │
  ├── Contact local help / rescue
  │
  └── Continue attempting communication
          │
          ▼
       Result
          │
          ▼
        Father
```

The principle is simple:

> **Kural doesn't stop because the first communication attempt failed.**

This is particularly important in India, where communication can cross languages, networks, devices, and very different levels of digital access.

---

## 3. Connect people to businesses that don't have APIs

### "Find me a mechanic."

A person's bike will not start.

They say:

> **"Kural, my bike won't start. Find someone nearby who can come today. Ask how much they'll charge, but don't book anything."**

Kural discovers a nearby mechanic.

The mechanic does not need an app.

The mechanic does not need an API.

The mechanic does not need to understand how AI works.

Kural calls.

For example:

> **"Namaste, I'm Kural, an AI voice operating system calling on behalf of Bharani. His bike isn't starting. Can you come to his home today?"**

The mechanic responds naturally.

Kural can speak the language appropriate for the conversation, extract the useful information, and return it to the user:

```json
{
  "availability": "18:00",
  "visit_charge_inr": 200,
  "repair_cost": "after inspection",
  "language": "hi-IN"
}
```

Kural then tells the user:

> **"He can come at 6 PM. The visit charge is ₹200. The repair cost will be given after inspection. Shall I confirm?"**

Only after the user approves does Kural commit the action.

### This creates a new concept: Human API

Traditional software:

```
AI
 ↓
API
 ↓
Service
 ↓
Result
```

Kural:

```
AI
 ↓
Human API
 ↓
Person
 ↓
Conversation
 ↓
Result
```

**If a service doesn't have an API, Kural calls it.**

That means the long tail of Indian businesses can become reachable through the same intent-driven interface.

Mechanics.

Clinics.

Tutors.

Drivers.

Electricians.

Local stores.

Repair technicians.

Small businesses.

People.

---

# One OS. One Communication Layer.

These three use cases look different.

They are actually the same problem.

```
                         KURAL OS
                            │
                       USER INTENT
                            │
             ┌──────────────┼──────────────┐
             │              │              │
           FAMILY        EMERGENCY      BUSINESS
             │              │              │
          People          People       Businesses
             │              │              │
             └──────────────┼──────────────┘
                            │
                      COMMUNICATION
                            │
                  ┌─────────┼─────────┐
                  │         │         │
                 CALL     MESSAGE     API
                  │         │         │
                  └─────────┼─────────┘
                            │
                       FOLLOW-THROUGH
                            │
                         RESULT
```

Kural connects:

**People to people.**

**People to help.**

**People to businesses.**

The common abstraction is **communication with intent and follow-through**.

---

# Kural OS Architecture

```
                         YOU
                          │
                          │ Voice
                          ▼
                 ┌─────────────────┐
                 │   KURAL OS      │
                 │                 │
                 │ Intent          │
                 │ Relationships   │
                 │ Missions        │
                 │ Policy          │
                 │ Memory          │
                 │ Communication   │
                 └────────┬────────┘
                          │
              ┌───────────┼───────────┐
              ▼           ▼           ▼
           DEVICE        API       HUMAN API
              │           │           │
          Camera        Maps       Mechanic
          Phone         Services    Tutor
          Apps          Calendar   Clinic
              │           │           │
              └───────────┼───────────┘
                          ▼
                     EXECUTION
                          │
                          ▼
                    VERIFICATION
                          │
                          ▼
                         YOU
```

Kural separates **understanding** from **execution**.

The AI interprets what the person wants.

A deterministic policy layer decides what Kural is allowed to do.

Capability adapters perform the action.

The mission runtime keeps track of what is happening.

Verification determines whether the requested outcome actually occurred.

This makes Kural more than a voice chatbot.

It is a **communication operating system**.

---

# Voice First

Kural is designed around voice because communication should not require learning an interface.

Instead of configuring relationships through forms:

> "Krishna is my son."

Instead of configuring communication preferences through settings:

> "When I ask you to call someone, speak Hindi unless they speak Tamil."

Instead of configuring spending rules through menus:

> "Don't automatically book anything that costs more than ₹500."

Kural converts these statements into structured configuration and policy.

```
VOICE
  ↓
Configuration Intent
  ↓
Policy
  ↓
Validation
  ↓
Persistent Configuration
```

The principle:

> **The phone should not make the user learn its interface. The OS should learn how the user wants to use the phone.**

---

# Communication Missions

A Kural request can become a mission rather than a one-shot command.

Example:

> "Find a mechanic, ask the price, tell me, and only book if I approve."

The mission can move through:

```
MISSION_CREATED
      ↓
DISCOVERING_PROVIDER
      ↓
CONTACTING_PROVIDER
      ↓
CONVERSATION
      ↓
RESULT_EXTRACTED
      ↓
AWAITING_APPROVAL
      ↓
COMMITTED
      ↓
VERIFIED
```

A mission can also fail, expire, or be cancelled.

This gives Kural, a voice operating system, something traditional voice assistants lack:

**persistent responsibility for the task.**

---

# Human API

Most digital infrastructure assumes the other side has an API.

Real life doesn't.

A mechanic has a phone number.

A local electrician has WhatsApp.

A small clinic may have a receptionist.

A family member may only answer calls.

Kural treats these people and services as communication capabilities.

The Human API layer can use:

- phone calls
- WhatsApp
- SMS
- email
- Kural-to-Kural communication
- other available channels

Kural must identify itself as an AI voice operating system when interacting with people.

It does not secretly impersonate the user.

And consequential actions such as booking or payment require explicit user approval.

---

# Android

The Android application is the user-facing body of Kural OS.

It provides:

- voice interaction
- microphone access
- device capabilities
- camera access
- confirmations
- notifications
- mission results
- the Kural voice-first interface

The Android app does not contain the core intelligence or telephony secrets.

The backend provides:

- intent interpretation
- mission orchestration
- policy
- capability routing
- Human API
- persistence
- verification

The separation allows Kural OS to evolve beyond a single device.

---

# Try Kural OS

## Fastest local demo

You need Docker and a Gemini API key.

```bash
docker compose up --build
```

Open:

**http://localhost:8000**

Enter your Gemini key in the browser and start Kural.

The local demo can run with simulated calls so that the entire experience works without a phone carrier account.

## Real phone calls

For real Human API calls, configure:

```env
HELP_SIMULATE_CALLS=0

EXOTEL_API_KEY=...
EXOTEL_API_TOKEN=...
EXOTEL_ACCOUNT_SID=...
EXOTEL_NUMBER=...

KURAL_PUBLIC_URL=https://your-public-kural-url

GEMINI_API_KEY=...
```

Then:

```bash
docker compose down
docker compose up --build
```

For local development, `KURAL_PUBLIC_URL` must be reachable by the telephony provider. A localhost URL is not sufficient for an external telephony service.

The Android application can run separately against the backend.

---

# The Vision

Kural is not trying to build another chatbot.

It is trying to change the interaction model between people and the digital world.

Today:

```
Person
 ↓
Phone
 ↓
Apps
 ↓
Services
 ↓
People
```

The person has to understand the system.

Kural reverses that relationship:

```
Person
 ↓
Intent
 ↓
Kural OS
 ↓
World
```

The OS understands the person.

That is the idea behind:

# **Kural OS**
## **The communication reimagined for New India.**

**You speak what you want. Kural figures out who, what, how, and follows through.**
