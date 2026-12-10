# 12 · Front-end architecture

Part of the AI Support Chatbot design package · [Index](00-index.md) · [Canonical reference](_canonical-reference.md)

**In plain words:** this document describes the two screens people actually touch: the chat window that shoppers use (`web-chat`) and the screen where support staff pick up conversations (`agent-console`). It explains how the reply appears word by word, how the screen reacts to each event the server sends, what the customer sees when something goes wrong, and how we keep the screens safe, fast and usable by everyone.

## Contents

- [1. The two front ends](#1-the-two-front-ends)
- [2. Technology choices](#2-technology-choices)
- [3. Folder structure](#3-folder-structure)
- [4. Component catalogue](#4-component-catalogue)
- [5. Client state model](#5-client-state-model)
- [6. How each streaming event changes the screen](#6-how-each-streaming-event-changes-the-screen)
- [7. Time to first token](#7-time-to-first-token)
- [8. Handling limits and errors](#8-handling-limits-and-errors)
- [9. Reconnect and retry rules](#9-reconnect-and-retry-rules)
- [10. Sign-in in the browser](#10-sign-in-in-the-browser)
- [11. Safe rendering of model output](#11-safe-rendering-of-model-output)
- [12. Design tokens](#12-design-tokens)
- [13. Accessibility](#13-accessibility)
- [14. Responsive behaviour](#14-responsive-behaviour)
- [15. Performance budget](#15-performance-budget)
- [16. Front-end telemetry](#16-front-end-telemetry)
- [17. Testing](#17-testing)
- [18. Assumptions made in this document](#18-assumptions-made-in-this-document)
- [Related documents](#related-documents)

---

## 1. The two front ends

| Front end | Who uses it | What it is | Where it runs |
|---|---|---|---|
| `web-chat` | shoppers (role `customer`) | a chat window that opens from a button in the corner of the shop pages | inside the shop website, and inside the shop app through an embedded web view **(A)** |
| `agent-console` | support staff (role `agent`) | a full-page work screen: a queue of handovers on the left, the live conversation in the middle, customer context on the right | a staff-only web address behind single sign-on |

Both are single-page applications: the page loads once, and after that only data travels to and from the server. Both talk to the same API under `/api/v1` through `edge` and `api-gateway`. Neither talks to a database, to `kafka` or to an AI provider directly.

What each one must do well:

- **`web-chat`** must feel instant, must never slow the shop page it sits on, and must make it obvious when a real action (such as a refund) needs the customer's confirmation.
- **`agent-console`** must give an agent the whole story at a glance, so the customer never has to repeat themselves after "Let me get my manager."

---

## 2. Technology choices

| Need | Choice | Why |
|---|---|---|
| Building the screens | React with TypeScript | named in the canonical reference; TypeScript catches mistakes such as a misspelt event name before the code runs |
| Client state | one small state store per app (Zustand **(A)**) | the chat has a handful of state values, not hundreds; a small store keeps the bundle small and the logic easy to test |
| Receiving the streamed reply | Server-Sent Events read through `fetch` with a streaming reader | see below |
| Calling the rest of the API | a typed client generated from [openapi.yaml](openapi.yaml) | request and response shapes cannot drift from the specification |
| Build tool | Vite **(A)** | fast builds and automatic splitting of the code into small files |
| Styling | CSS custom properties fed by the design tokens in section 12 | the shop can restyle the window without touching component code |

### Why `fetch` and not the browser's built-in event reader

**Server-Sent Events (SSE)** is a way for the server to push text to the screen as it is written. Browsers have a built-in reader for it, but that reader has two limits that rule it out for us:

1. It can only make GET requests. Our send-message call is a POST: `POST /conversations/{conversation_id}/messages`. The customer's message travels in the request body, and the reply streams back on the same call.
2. It cannot add an `Authorization` header, and every one of our endpoints needs a bearer token.

So we make the call with `fetch`, and read the response body piece by piece as it arrives:

```ts
const response = await fetch(url, {
  method: 'POST',
  headers: {
    'Authorization': `Bearer ${accessToken}`,
    'Content-Type': 'application/json',
    'Accept': 'text/event-stream',
    'Idempotency-Key': idempotencyKey,       // one fresh key per press of Send
    'X-Request-Id': requestId,               // our own ID for this one call
  },
  body: JSON.stringify(payload),
  signal: abortController.signal,            // lets the customer press Stop
});

const reader = response.body!.getReader();
const decoder = new TextDecoder();           // turns bytes into text
let buffer = '';

while (true) {
  const { value, done } = await reader.read();
  if (done) break;
  buffer += decoder.decode(value, { stream: true });
  buffer = parseCompleteEvents(buffer, dispatchStreamEvent);
}
```

Five details matter in the parser:

- **An event can be split across two network pieces.** The parser only handles an event once it has seen the blank line that ends it. The unfinished remainder stays in the buffer.
- **A character can be split too.** Hindi characters take several bytes. `decode(value, { stream: true })` keeps half a character back until the rest arrives, so no broken letters appear.
- **Every event has a number.** The `id:` line is a counter that starts at 1 for each reply. The client remembers the last number it saw; it needs it to reconnect (section 9).
- **Lines that start with a colon are heartbeats.** The server sends `: ping` when nothing else has been sent for a while. The parser shows nothing for them, but notes that the connection is alive.
- **Errors before the stream starts are not events.** If the HTTP status is not 200, the body is a problem-details JSON object (`application/problem+json`), not a stream. The client checks the status first.

The same reader is used in `agent-console` for `GET /agent/handoffs/{handoff_id}/events`, because that call needs a bearer token as well.

What the stream looks like on the wire (values are examples; [06-api-specification.md](06-api-specification.md) and [openapi.yaml](openapi.yaml) are the contract):

```text
retry: 3000

event: meta
id: 1
data: {"message_id":"0190a1f2-…","route_tier":"T1","cache_hit":false}

event: tool
id: 2
data: {"tool_name":"get_order_status","status":"started"}

event: tool
id: 3
data: {"tool_name":"get_order_status","status":"succeeded"}

event: token
id: 4
data: {"text":"Your order is out for delivery. "}

event: token
id: 5
data: {"text":"It should reach you by tomorrow evening."}

event: done
id: 6
data: {"finish_reason":"stop","usage":{"prompt_tokens":0,"completion_tokens":0,"total_tokens":0}}
```

If the flag `streaming.enabled` is off, or a client asks for `application/json`, the same call returns the whole reply as one JSON object. `web-chat` handles this too: it simply shows the complete reply at once.

---

## 3. Folder structure

Both apps live in one front-end workspace so they can share components, the API client and the stream reader. The exact names are a proposal **(A)**.

```text
frontend/
├── apps/
│   ├── web-chat/
│   │   ├── src/
│   │   │   ├── loader/              # tiny script the shop page loads; shows the chat button
│   │   │   ├── components/
│   │   │   │   ├── ChatWindow.tsx
│   │   │   │   ├── MessageList.tsx
│   │   │   │   ├── MessageBubble.tsx
│   │   │   │   ├── StreamingText.tsx
│   │   │   │   ├── Composer.tsx
│   │   │   │   ├── TypingIndicator.tsx
│   │   │   │   ├── ToolActivityChip.tsx
│   │   │   │   ├── ActionConfirmCard.tsx
│   │   │   │   ├── HandoffBanner.tsx
│   │   │   │   ├── FeedbackButtons.tsx
│   │   │   │   ├── RateLimitNotice.tsx
│   │   │   │   ├── ErrorNotice.tsx
│   │   │   │   └── UsageMeter.tsx
│   │   │   ├── state/
│   │   │   │   ├── chatStore.ts     # the one store for the chat window
│   │   │   │   ├── streamReducer.ts # stream event + old state -> new state
│   │   │   │   └── types.ts         # the types in section 5
│   │   │   ├── telemetry/           # time to first token and other measurements
│   │   │   └── main.tsx
│   │   └── tests/
│   └── agent-console/
│       ├── src/
│       │   ├── components/
│       │   │   ├── HandoffQueue.tsx
│       │   │   ├── ConversationPane.tsx
│       │   │   ├── CustomerContextPanel.tsx
│       │   │   ├── ReplyBox.tsx
│       │   │   └── ResolveDialog.tsx
│       │   ├── state/
│       │   └── main.tsx
│       └── tests/
└── packages/
    ├── api-client/                  # typed client generated from openapi.yaml
    ├── sse/                         # fetch-based stream reader and event parser
    ├── auth/                        # sign-in with PKCE, token kept in memory, silent refresh
    ├── safe-render/                 # the only place model text is turned into screen output
    └── ui/                          # design tokens and shared small components
```

Rules that keep this tidy:

- Components never call `fetch` themselves. They read from the store and call store actions.
- Only `packages/sse` knows the wire format of the stream. Everything else sees typed events.
- Only `packages/safe-render` may turn model text into screen output (section 11).
- Only `packages/auth` touches tokens.

---

## 4. Component catalogue

### `web-chat`

| Component | Purpose | Streaming event or endpoint it uses |
|---|---|---|
| `ChatWindow` | the frame: header, message area, composer; opens and closes; starts or resumes a conversation; holds the "Talk to a person" button | `POST /conversations`, `GET /conversations`, `GET /conversations/{conversation_id}`, `POST /conversations/{conversation_id}/handoff` |
| `MessageList` | scrolling list of messages; loads earlier messages; keeps the newest in view unless the customer has scrolled up | `GET /conversations/{conversation_id}/messages` |
| `MessageBubble` | one message, styled by who wrote it (`user`, `assistant`, `agent`, `system`) | `meta` (links the bubble to its `message_id`) |
| `StreamingText` | shows the reply text as it arrives, through the safe renderer | `token` |
| `Composer` | text box and send button; counts characters up to the 2,000 limit; becomes a Stop button while a reply streams | `POST /conversations/{conversation_id}/messages` |
| `TypingIndicator` | three moving dots between pressing send and the first text | shown from send until the first `token`; removed on `token`, `done` or `error` |
| `ToolActivityChip` | a small label such as "Checking your order" while a commerce system is called | `tool` |
| `ActionConfirmCard` | a card with the summary of an action, a Confirm button, a Cancel button and the expiry time | `action_required`; `POST /conversations/{conversation_id}/actions/{action_id}/confirm` and `/cancel` |
| `HandoffBanner` | tells the customer a person is taking over, with their place in the queue | `handoff` |
| `FeedbackButtons` | thumbs up and thumbs down under a finished reply | shown after `done`; `POST /messages/{message_id}/feedback` |
| `RateLimitNotice` | the speed-limit message with a countdown | 429 `rate_limited` and its `Retry-After` header |
| `ErrorNotice` | every other problem, with a "Try again" or "Talk to a person" button where that helps | `error` event; problem-details errors such as `input_blocked`, `quota_exceeded`, `upstream_unavailable` |
| `UsageMeter` | a simple bar showing how much of today's allowance is used | `GET /me/usage`; refreshed from `usage` in `done` |

### `agent-console`

| Component | Purpose | Endpoint it uses |
|---|---|---|
| `HandoffQueue` | list of waiting handovers, oldest and highest priority first, with reason and waiting time; a Claim button on each | `GET /agent/handoffs`, `POST /agent/handoffs/{handoff_id}/claim` |
| `ConversationPane` | the conversation so far and new messages as they arrive | `GET /agent/handoffs/{handoff_id}/events` |
| `CustomerContextPanel` | why the handover happened (`reason_code`), priority, the tiers and tools the bot used, any pending action | data delivered with the handover in `GET /agent/handoffs` and its event stream |
| `ReplyBox` | where the agent types a reply to the customer | `POST /agent/handoffs/{handoff_id}/messages` |
| `ResolveDialog` | confirms closing the handover and records the outcome | `POST /agent/handoffs/{handoff_id}/resolve` |

### Component tree for `web-chat`

```mermaid
flowchart TB
    LD["web-chat loader<br/>chat button on the shop page"]
    CW["ChatWindow"]
    HB["HandoffBanner"]
    ML["MessageList"]
    AC["ActionConfirmCard"]
    RN["RateLimitNotice"]
    EN["ErrorNotice"]
    CO["Composer"]
    UM["UsageMeter"]
    MB["MessageBubble"]
    TI["TypingIndicator"]
    ST["StreamingText"]
    TC["ToolActivityChip"]
    FB["FeedbackButtons"]
    SR["Chat store<br/>client state"]
    SC["Stream reader<br/>fetch plus event parser"]

    LD -->|"loads on first click"| CW
    CW --> HB
    CW --> ML
    CW --> AC
    CW --> RN
    CW --> EN
    CW --> CO
    CW --> UM
    ML --> MB
    ML --> TI
    MB --> ST
    MB --> TC
    MB --> FB
    SC -.->|"typed events"| SR
    SR -.->|"state"| CW
    CO -.->|"send action"| SR

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class LD,CW,ML,MB,CO,TI ext
    class RN,UM door
    class EN guard
    class HB human
    class TC,SR,SC route
    class ST model
    class AC data
    class FB obs
```

**How to read this:** solid arrows mean "contains": `ChatWindow` contains `MessageList`, which contains `MessageBubble`, and so on. Dotted arrows show how data moves: the stream reader turns the server's events into typed events, the store turns those into state, and the components draw the state. Grey boxes are plain chat parts. Coloured boxes show which part of the system a component speaks for: blue for limits, red for errors and blocks, violet for the human handover, cyan for tools and client logic, pink for text written by the AI model, orange for actions waiting for confirmation, slate for feedback.

---

## 5. Client state model

The whole chat window is drawn from one state object. Five parts matter: the conversation, its messages, the status of the current stream, a pending action, and a handover.

```ts
// ---- values shared with the server (see the canonical reference) ----
type MessageRole = 'user' | 'assistant' | 'agent' | 'system';
type RouteTier = 'T0' | 'T1' | 'T2' | 'T3' | 'T4' | 'T5';
type ConversationStatus = 'open' | 'handed_off' | 'closed';
type HandoffStatus = 'queued' | 'claimed' | 'resolved' | 'abandoned';
type HandoffReason =
  | 'cancel_order' | 'dispute' | 'user_request' | 'negative_sentiment'
  | 'low_confidence' | 'policy_limit' | 'guardrail';
type PendingActionStatus =
  | 'awaiting_confirmation' | 'confirmed' | 'cancelled'
  | 'expired' | 'executed' | 'failed';
type ErrorCode =
  | 'validation_error' | 'unauthenticated' | 'forbidden' | 'not_found' | 'conflict'
  | 'input_blocked' | 'rate_limited' | 'quota_exceeded' | 'upstream_unavailable';
type ToolStatus = 'started' | 'succeeded' | 'failed';
type FinishReason =
  | 'stop' | 'length' | 'action_required' | 'handoff' | 'content_filtered';

// ---- 1. conversation ----
interface Conversation {
  id: string;
  status: ConversationStatus;
  locale: string;                 // 'en-IN' or 'hi-IN'
  startedAt: string;              // UTC timestamps as ISO strings
  lastMessageAt: string;
}

// ---- 2. messages ----
interface ToolActivity {
  toolName: string;               // for example 'get_order_status'
  status: ToolStatus;             // as sent in the `tool` event
}

interface ChatMessage {
  id: string;                     // temporary local id until `meta` brings message_id
  seq: number;
  role: MessageRole;
  text: string;                   // grows with every `token` event
  delivery: 'pending' | 'streaming' | 'complete' | 'interrupted' | 'failed';
  routeTier?: RouteTier;          // from `meta`
  cacheHit?: boolean;             // from `meta`
  tools: ToolActivity[];          // from `tool` events
  feedback?: 'up' | 'down';
}

// ---- 3. stream status ----
type StreamStatus =
  | 'idle' | 'sending' | 'streaming'
  | 'awaiting_confirmation' | 'handed_off' | 'done' | 'error';

interface ChatError {
  code: ErrorCode;
  message: string;                // safe text to show
  traceId?: string;               // shown as a short reference the customer can quote
  retryAfterSeconds?: number;     // from the Retry-After header on rate_limited
}

interface StreamState {
  status: StreamStatus;
  activeMessageId?: string;
  idempotencyKey?: string;        // one per press of Send; reused on every retry and reconnect
  requestId?: string;             // sent as X-Request-Id; used to match browser and server records
  lastEventId?: number;           // the `id` of the last event received; sent when reconnecting
  sentAtMs?: number;              // for time to first token
  firstTokenAtMs?: number;
  finishReason?: FinishReason;    // from `done`
  error?: ChatError;
}

// ---- 4. pending action ----
interface PendingAction {
  actionId: string;
  actionType: string;             // 'refund' in version 1
  summary: string;                // text to show on the card
  expiresAt: string;
  status: PendingActionStatus;
}

// ---- 5. handover ----
interface Handover {
  handoffId: string;
  reasonCode: HandoffReason;
  queuePosition: number;          // 1 means next; 0 means an agent already has the conversation
  status: HandoffStatus;
}

interface Budget {
  usedTokens: number;
  limitTokens: number;
  remainingTokens: number;
  resetsAt: string;               // when the count starts again
}

interface Usage {                 // from GET /me/usage
  plan: string;
  daily: Budget;
  monthly: Budget;
}

// ---- the whole store ----
interface ChatState {
  conversation: Conversation | null;
  messages: ChatMessage[];
  stream: StreamState;
  pendingAction: PendingAction | null;
  handover: Handover | null;
  usage: Usage | null;
}
```

Notes on the model:

- **Names.** The server sends names with underscores (`message_id`). The API client converts them once to the style used in TypeScript (`messageId`). Components never see the wire names.
- **One stream at a time.** The composer cannot send a second message while `stream.status` is `sending` or `streaming`.
- **State changes are pure functions.** Each stream event goes through `streamReducer(oldState, event)` and produces a new state. Nothing else changes `messages` during a stream. This makes the behaviour easy to test: feed in events, compare the result.
- **Nothing sensitive is saved in the browser.** The state lives in memory. Tokens are never placed in it (section 10). When the page reloads, the conversation is loaded again from the server.

---

## 6. How each streaming event changes the screen

`POST /conversations/{conversation_id}/messages` returns a stream of seven kinds of event.

| Event | Data | What the store does | What the customer sees |
|---|---|---|---|
| `meta` | `message_id`, `route_tier`, `cache_hit` | status becomes `streaming`; the empty assistant message gets its real `message_id` | nothing new yet; the typing dots stay |
| `token` | `text` | appends `text` to the active message; on the first one, records `firstTokenAtMs` | the typing dots disappear and text appears; each new piece is added to the same bubble |
| `tool` | `tool_name`, `status` (`started`, `succeeded` or `failed`) | adds or updates an entry in `tools` on the active message | a `ToolActivityChip` such as "Checking your order", which changes to a tick on `succeeded` and to a warning mark on `failed` |
| `action_required` | `action_id`, `action_type`, `summary`, `expires_at` | fills `pendingAction` with status `awaiting_confirmation` | an `ActionConfirmCard` with the summary, Confirm and Cancel buttons and the expiry time; keyboard focus moves to the card |
| `handoff` | `handoff_id`, `reason_code`, `queue_position` | fills `handover`; conversation status becomes `handed_off` | a `HandoffBanner`: "A member of our team will join this chat. You are number 2 in the queue." When `queue_position` is 0, an agent already has the conversation and the banner says so |
| `done` | `finish_reason`, `usage` | the active message becomes `complete`; `usage` is refreshed; status moves to `done`, or to `awaiting_confirmation` or `handed_off` when `finish_reason` says so | the Stop button turns back into Send; `FeedbackButtons` appear under the reply |
| `error` | `code`, `message` | the active message becomes `interrupted`; status becomes `error` | the text shown so far stays but is greyed out, because the answer is not complete; an `ErrorNotice` below it shows the `message` with "Try again" and "Talk to a person" |

The order of events is fixed: `meta` first; then any number of `tool` and `token` events; then at most one `action_required` or one `handoff`; then exactly one closing event, `done` or `error`. The client ignores event names and fields it does not know, so new ones can be added later without breaking older versions of the window.

What `finish_reason` means for the screen:

| `finish_reason` | Meaning | What the window does |
|---|---|---|
| `stop` | the answer is complete | shows `FeedbackButtons` |
| `length` | the answer reached the 600-token reply limit | shows a small note that the answer was shortened, and `FeedbackButtons` |
| `action_required` | the bot is waiting for the customer to confirm | keeps the `ActionConfirmCard` in focus |
| `handoff` | a person is taking over | keeps the `HandoffBanner` in view and starts checking for the agent's messages |
| `content_filtered` | the output guardrail held back the rest of the answer | shows the safe closing line the server sent, with a "Talk to a person" button |

What the composer shows in each state:

| State | Composer | Other parts |
|---|---|---|
| `idle` | text box and Send button ready | — |
| `sending` | text box locked; Send shows a spinner | the customer's bubble is already in the list; typing dots are visible |
| `streaming` | Send becomes Stop | text grows in the assistant bubble |
| `awaiting_confirmation` | text box ready, but the card asks for a decision first | `ActionConfirmCard` is visible |
| `handed_off` | text box ready; the placeholder says the message will go to a person | `HandoffBanner` is visible |
| `done` | returns to `idle` at once | `FeedbackButtons` are visible |
| `error` | text box ready with the customer's draft restored if the message was not accepted | `RateLimitNotice` or `ErrorNotice` is visible |

```mermaid
stateDiagram-v2
    state "Idle" as idle
    state "Sending" as sending
    state "Streaming" as streaming
    state "Awaiting confirmation" as awaiting_confirmation
    state "Handed off" as handed_off
    state "Done" as done
    state "Error" as error

    [*] --> idle
    idle --> sending: customer presses Send
    sending --> streaming: meta event arrives
    sending --> error: HTTP error before the stream starts
    streaming --> streaming: token or tool event
    streaming --> awaiting_confirmation: action_required then done
    streaming --> handed_off: handoff then done
    streaming --> done: done event
    streaming --> error: error event or reconnecting has failed
    awaiting_confirmation --> done: customer confirms or cancels or the action expires
    handed_off --> done: agent resolves the handover
    done --> idle: composer is ready again
    error --> sending: countdown ends or the customer presses Try again
    error --> idle: customer edits the message or closes the notice
```

**How to read this:** each rounded box is a state of the composer, and each arrow is the event that moves it to the next state. Start at the black dot. The normal path is Idle → Sending → Streaming → Done → Idle. Three other exits from Streaming exist: a card that waits for the customer's decision, a handover to a person, and an error. Every state has a way back to Idle, so the window can never get stuck.

Behaviour while handed over: the conversation status is `handed_off` and the bot stays silent. The customer can still type. Each message is sent with the same call and passed to the agent; the reply is a short stream of `meta` (with `route_tier` `T5`), `handoff` and `done`, with no AI text. The agent's replies arrive by short polling: every 3 seconds **(A)** the window calls `GET /conversations/{conversation_id}/messages` with the cursor from its last call and gets only the messages added since. Polling stops when the window is closed or the conversation is no longer `handed_off`. This is a version 1 simplification.

---

## 7. Time to first token

**Time to first token (TTFT)** is how long the customer waits between pressing Send and seeing the first word. Target SLO-2 says 95% of replies show their first word within 1,000 ms.

### Why streaming makes waiting feel shorter

A full reply may take up to 3,000 ms (SLO-1). Without streaming, the customer stares at a blank space for all of that time and then gets a block of text. With streaming, words start to appear after about a second, and the customer reads along while the rest is written.

It is like watching someone type a message to you. The total time is the same, but you are never left wondering whether anything is happening. People judge a wait mostly by how long it takes for *something* to happen, not by when the last word lands.

### What the screen does, moment by moment

| Moment | What the customer sees | Why |
|---|---|---|
| the instant Send is pressed | their own message in the list, and the typing dots | shown from the browser's own state without waiting for the server, so the window reacts at once |
| `meta` arrives | no visible change | the server has accepted the message and chosen a tier |
| a `tool` event arrives | "Checking your order" | a tool call takes time; saying what is happening is better than silent dots |
| the first `token` arrives | text replaces the dots | this is the moment TTFT measures |
| more `token` events | the text grows | the customer is already reading |
| `done` | thumbs appear, Send is ready | the reply is complete |

One detail comes from our safety design. The server releases text one sentence at a time, because `StreamGuard` holds each sentence until it has been checked (ADR-022). So text arrives in sentence-sized steps, not letter by letter. To keep the feeling of someone typing, `StreamingText` reveals each new sentence smoothly, word after word, over a brief moment. When the customer has asked their device for reduced motion, the sentence simply appears.

Things the front end does to protect TTFT:

- The chat code is already loaded and the conversation already created before the first message is sent.
- The access token is refreshed ahead of time, so a send never waits for a token.
- Screen updates are grouped into one per animation frame, so a burst of `token` events does not make the page stutter.

---

## 8. Handling limits and errors

There are two ways a problem can reach the browser:

- **Before the stream starts:** an ordinary HTTP error with a problem-details body (`type`, `title`, `status`, `code`, `detail`, `trace_id`).
- **After the stream starts:** an `error` event with `code` and `message`.

The client always decides what to do from the `code`, never from the HTTP status alone. Two different problems share status 429.

| `code` | HTTP status | What the customer sees | Composer | Automatic retry |
|---|---|---|---|---|
| `rate_limited` | 429 | `RateLimitNotice` with the exact text "You are sending messages too quickly. Please wait 30 seconds." and a countdown that starts from the `Retry-After` header | Send is disabled and shows the seconds left; the waiting message stays in the list, marked "waiting to send" | yes, once: when the countdown reaches zero the waiting message is sent again by itself with the same `Idempotency-Key` |
| `quota_exceeded` | 429 | `ErrorNotice`: "You have reached today's usage limit. You can still ask to talk to a person.", the time the allowance returns (`resets_at` from `GET /me/usage`), and a "Talk to a person" button; `UsageMeter` shows a full bar | Send to the assistant is disabled until the reset | never |
| `input_blocked` | 422 | `ErrorNotice` under the customer's message: a polite line saying the assistant cannot help with that request, and what it can help with (orders, returns, shipping, payments, account) | ready; the customer may rephrase | never |
| `upstream_unavailable` | 503, or an `error` event | `ErrorNotice` with the server's own safe sentence, for example "Sorry, I could not finish that answer. Please try again, or ask to talk to a person.", and two buttons: "Try again" and "Talk to a person" | ready | one quiet retry if no text has been shown yet **(A)** |
| `unauthenticated` | 401 | nothing, if the silent refresh works; otherwise a "Sign in to continue" prompt with the draft kept | paused during refresh | one retry after a successful refresh |
| `validation_error` | 400 | a short hint under the text box; the character counter already prevents the common case (over 2,000 characters) | ready | none |
| `conflict` | 409 | on Confirm or Cancel: `ActionConfirmCard` updates to say the action was already confirmed or has expired. On Send: a reply is already in progress for this conversation, so the window waits for it to finish | ready | none |
| `not_found` | 404 | "This conversation is no longer available", with a button to start a new one | ready after a new conversation is created | none |
| `forbidden` | 403 | a general error with the `trace_id` as a reference | ready | none |

Details for the four cases that matter most:

**`rate_limited`.** The canonical message says 30 seconds; the countdown uses the real number from `Retry-After`, and the two normally match. The countdown is shown inside the Send button so the customer sees exactly when they can continue. We never send early: a request sent before the time is up would only be refused again. The server also sends the headers `RateLimit-Limit`, `RateLimit-Remaining` and `RateLimit-Reset` with every reply to a message, so the window knows how close the customer is to the limit before it is ever reached.

**`quota_exceeded`.** This is not a speed problem, so waiting 30 seconds will not help; there is no `Retry-After` header. The window calls `GET /me/usage` and tells the customer when the allowance returns. The customer can still reach a human through `POST /conversations/{conversation_id}/handoff`: asking for a person uses no AI tokens, and someone with a real problem should not be locked out by a budget.

**`input_blocked`.** The input guardrail refused the message. We show a calm, neutral line. We do not say which rule fired, and we do not accuse the customer of anything. The blocked text is not retried.

**`upstream_unavailable`.** The AI providers or a commerce system cannot be reached. The canonical rule applies: the customer sees a polite "please try again" message and is offered a human handover. Nothing is silently dropped. In version 1 this is the only error code that can arrive inside a stream.

Every error notice shows a short reference taken from the `trace_id`, so that a customer who contacts support can quote it.

---

## 9. Reconnect and retry rules

A reply is created by a POST. Sending a POST twice could create two replies, or worse, two actions. So retries follow strict rules.

| # | Situation | Rule |
|---|---|---|
| 1 | Every send | A fresh `Idempotency-Key` is created when the customer presses Send and travels with the request. Every retry and every reconnect for that message reuses the same key, so the server (`idem:{idempotency_key}`, kept 24 hours) runs it only once. A `POST` without a key is refused with 400 `validation_error`. |
| 2 | The request fails before any answer (network error, or no response headers within 10 seconds **(A)**) | Retry up to 2 times **(A)**, waiting about 1 second and then about 3 seconds, each with a small random extra so many browsers do not retry in step. Same key. |
| 3 | The stream closes after `meta` but before `done` or `error` | Reconnect. Keep the text shown so far. Wait 3 seconds (the server's `retry: 3000` line asks for this), then send **the same request again**: same body, same `Idempotency-Key`, plus the header `Last-Event-ID` with the number of the last event received. The server replays only the events that were missed and then carries on live. The AI model is not called again, so nothing is paid for twice. |
| 4 | The reconnect comes late | Within 10 minutes the server still holds the stream state (`stream:{message_id}`) and replays the missed events. After that, if the reply was saved, the server sends a short rebuilt stream: `meta`, one `token` with the full text, `done`. The window replaces the partial text with it. If the reply had failed, the same `error` event comes again. |
| 5 | Nothing at all arrives for 45 seconds during a stream **(A)** | The server sends a `: ping` heartbeat after every 15 seconds of silence **(A)**, so 45 silent seconds mean the connection is lost. Apply rule 3. |
| 6 | Reconnecting fails 3 times in a row **(A)** | Stop trying. Grey out the partial text and show `ErrorNotice` with "Try again" (same key) and "Talk to a person". |
| 7 | 429 `rate_limited` | Wait for `Retry-After`, then send the waiting message once more with the same key. Never retry sooner. |
| 8 | 429 `quota_exceeded`, 422 `input_blocked`, 400, 403, 404, 409 | Never retry automatically. A retry cannot succeed. |
| 9 | 401 `unauthenticated` | Refresh the token once, then retry once with the same key. If the refresh fails, ask the customer to sign in. |
| 10 | 503 `upstream_unavailable` | One quiet retry if nothing has been shown **(A)**; otherwise show the notice and let the customer choose. |
| 11 | The device goes offline | Show "You are offline" in `ErrorNotice`, keep the draft, and unlock Send when the connection returns. |
| 12 | Confirm or Cancel on an `ActionConfirmCard` | Buttons lock after the first press. The call carries its own `Idempotency-Key`. A 409 `conflict` means the decision was already recorded or the action expired: reload the conversation and show the final state. |
| 13 | The customer presses Stop | The browser cancels the request. The text shown so far stays and is marked as stopped. Nothing is retried. |
| 14 | `agent-console` event stream drops | It is a GET, so reconnecting is safe. Reconnect after 1, 2, 4, 8 seconds and so on, up to 30 seconds **(A)**, sending `Last-Event-ID` so that only newer events are sent. |

---

## 10. Sign-in in the browser

Sign-in follows the design in [11-security-architecture.md](11-security-architecture.md): OpenID Connect with `identity`, using the authorisation-code flow with PKCE.

**Why PKCE.** A web page cannot keep a secret, since anyone can read its code. PKCE lets the browser prove, with a one-time random value, that the app that finished the sign-in is the same app that started it.

**The flow in `web-chat`:**

1. The customer opens the chat. If they are already signed in to the shop, `identity` recognises their session and issues tokens without showing a sign-in page.
2. If they are not signed in, the window shows a "Sign in to chat" button. The browser goes to `identity`, the customer signs in (with their shop account or another account), and `identity` sends the browser back with a one-time code.
3. The app exchanges the code, together with its PKCE value, for an access token, an ID token and a refresh token.

**Where tokens are kept.** In memory only: in a variable inside the `auth` package that no other code can read. They are never written to local storage, session storage or a cookie that scripts can read. If a harmful script ever ran on the page, stored tokens would be the first thing it stole. Tokens in memory vanish when the tab closes.

**Silent refresh.** The access token lives for 15 minutes **(A)**. About one minute before it expires **(A)**, the `auth` package quietly uses the refresh token to get a new one. Each refresh token works once and is replaced, and lasts at most 8 hours **(A)**. The customer notices nothing.

**After a page reload.** The memory is empty, so the tokens are gone. The app asks `identity` again; as long as the customer's sign-in session is still alive there, new tokens come back without a sign-in page.

**When refresh fails.** The window keeps the customer's draft, shows "Sign in to continue", and resumes after sign-in.

**`agent-console`** uses the same flow, but `identity` sends staff to the company's single sign-on. Staff sessions end after 8 hours **(A)**. The console also signs out after a period without activity, because a support screen left open shows customer conversations.

The token is sent only to our own API address, in the `Authorization` header. It is never placed in a web address, where it could end up in browser history.

---

## 11. Safe rendering of model output

Text written by an AI model is **untrusted**. A clever message, or a poisoned document, could push the model to write something that harms the customer if the browser trusted it: a script, a fake "sign in again" form, or a link to a look-alike website. The same care applies to customer text shown in `agent-console`.

Our rules:

| Rule | What it means in practice |
|---|---|
| Treat output as plain text | text is inserted as text, so the browser shows a script tag as harmless characters instead of running it |
| Allow only a restricted Markdown subset | paragraphs, line breaks, **bold**, *italic*, bullet lists, numbered lists and links; nothing else |
| Never raw HTML | HTML inside the text is shown as characters; the code never uses React's raw-HTML escape hatch, and a lint rule fails the build if someone tries |
| No images, frames, forms, tables or embedded media | none of these can be produced by the renderer |
| Links only for an allow-list of the shop's own addresses | a link is made clickable only if it uses `https` and its host is on the list, for example `shop.example` and `help.shop.example` **(A)**; any other link is shown as plain text that cannot be clicked |
| Links open safely | allowed links open in a new tab with no access back to the chat page |
| One place does the rendering | only `packages/safe-render` turns model text into screen output; `StreamingText` and `ConversationPane` both use it |
| The server's `summary` is text too | the text on `ActionConfirmCard` comes from our own code on the server, but it is still shown as plain text |

Two more layers back this up:

- A **content security policy** on both apps tells the browser to run scripts only from our own files and to connect only to our API and `identity`. Even if something slipped through, it could not load outside code or send data elsewhere.
- The **output guardrail** on the server (stage S9) already strips markup from replies. The front end does not rely on this; it applies its own rules regardless.

Why the allow-list matters: a shopper trusts a link that appears inside the shop's own chat window. If the bot could be tricked into showing any link, that trust could be used to send people to a fake payment page.

---

## 12. Design tokens

A **design token** is a named value (a colour, a size, a gap) used everywhere instead of a raw number. Changing the token changes every place that uses it.

### Neutral set for the chat window **(A)**

| Token | Value | Used for | Contrast |
|---|---|---|---|
| `color-surface` | `#FFFFFF` | window background | — |
| `color-surface-muted` | `#F1F5F9` | assistant and agent bubbles, header strip | — |
| `color-text` | `#0F172A` | main text | 17.85 : 1 on `#FFFFFF`; 16.3 : 1 on `#F1F5F9` |
| `color-text-muted` | `#475569` | times, hints, placeholder | 7.58 : 1 on `#FFFFFF`; 6.92 : 1 on `#F1F5F9` |
| `color-accent` | `#2563EB` | customer bubble, Send button, focus ring | white text on it: 5.17 : 1 |
| `color-accent-strong` | `#1D4ED8` | Send button when hovered or pressed | white text on it: 6.7 : 1 |
| `color-on-accent` | `#FFFFFF` | text on accent colours | — |
| `color-border` | `#CBD5E1` | dividers between areas (decoration only) | — |
| `color-border-strong` | `#64748B` | outline of the text box and buttons | 4.76 : 1 on `#FFFFFF` |
| `color-danger` | `#B91C1C` | error text and icons | 6.47 : 1 on `#FFFFFF` |

### Status chips: the part colours

Chips reuse the colours that mark each part of the system in every diagram of this package (section 17 of the canonical reference). The same colour therefore means the same thing on the screen and in the documents. Colour is always backed by a text label and an icon.

| Chip or notice | Shown when | Fill | Border | Text | Part colour |
|---|---|---|---|---|---|
| Tool activity ("Checking your order") | `tool` event | `#A5F3FC` | `#0891B2` | `#164E63` | `route` (cyan) |
| Confirmation needed | `action_required` event | `#FED7AA` | `#EA580C` | `#7C2D12` | `data` (orange) |
| Handed to a person | `handoff` event | `#DDD6FE` | `#7C3AED` | `#4C1D95` | `human` (violet) |
| Blocked or failed | `input_blocked`, `error` event | `#FECACA` | `#DC2626` | `#7F1D1D` | `guard` (red) |
| Limit reached | `rate_limited`, `quota_exceeded` | `#BFDBFE` | `#2563EB` | `#1E3A8A` | `door` (blue) |
| Assistant is busy | `upstream_unavailable` | `#FBCFE8` | `#DB2777` | `#831843` | `model` (pink) |
| Answered from help pages (`agent-console` only) | `route_tier` is `T3` | `#BBF7D0` | `#16A34A` | `#14532D` | `know` (green) |
| Saved answer (`agent-console` only) | `cache_hit` is true | `#FDE68A` | `#D97706` | `#78350F` | `cache` (amber) |
| Neutral information | anything else | `#F1F5F9` | `#94A3B8` | `#0F172A` | `ext` (light grey) |

Every chip's text colour on its fill has a contrast of at least 6.9 : 1.

### Type, spacing and radius **(A)**

| Group | Token | Value | Used for |
|---|---|---|---|
| Type | `font-family` | the device's own system font | everything; no font files to download |
| Type | `text-xs` | 12 px | times, chip labels |
| Type | `text-sm` | 14 px | hints, notices |
| Type | `text-md` | 16 px | message text and the text box |
| Type | `text-lg` | 20 px | window title |
| Type | `line-height` | 1.5 | all text |
| Spacing | `space-1` | 4 px | gap between icon and label |
| Spacing | `space-2` | 8 px | padding inside chips; gap between bubbles from the same sender |
| Spacing | `space-3` | 12 px | padding inside bubbles |
| Spacing | `space-4` | 16 px | window padding; gap between different senders |
| Spacing | `space-6` | 24 px | gap around cards and banners |
| Radius | `radius-sm` | 6 px | buttons, text box |
| Radius | `radius-md` | 12 px | bubbles, cards |
| Radius | `radius-lg` | 16 px | the chat window itself |
| Radius | `radius-full` | 999 px | chips, the round chat button |

Message text is 16 px on purpose: smaller text in a text box makes some phones zoom the page when the customer taps it.

---

## 13. Accessibility

The chat must work for people who use a keyboard only, a screen reader, high zoom or reduced motion. We aim for the AA level of the common web accessibility guidelines.

### Keyboard

| Key | What it does |
|---|---|
| Tab and Shift+Tab | move through the chat button, header buttons, messages with actions, the text box and Send, in the order they appear |
| Enter in the text box | sends the message |
| Shift+Enter | adds a new line |
| Escape | closes the chat window and returns focus to the chat button |
| Enter or Space on a button | presses it |

- When the window opens, focus moves to the text box. When it closes, focus returns to the button that opened it.
- On small screens the window covers the page; focus is then kept inside the window until it is closed.
- When an `ActionConfirmCard` appears, focus moves to the card. The Confirm button's name includes what is being confirmed (for example "Confirm refund of ₹1,299"), so it makes sense when read alone.
- Every control that can be focused shows a clear focus ring in `color-accent`.

### Screen readers and streamed text

Streamed text is a trap for screen readers: if every small piece were announced as it arrived, the listener would hear a stutter of fragments.

Our approach:

- The visible bubble (`StreamingText`) updates freely, but is hidden from announcements while it streams.
- A separate, visually hidden **live region** (a part of the page that screen readers announce when it changes, set to "polite" so it does not interrupt) receives the reply **one complete sentence at a time**.
- This fits the server's behaviour: text is released sentence by sentence by `StreamGuard`. If a piece ends mid-sentence, the client waits for the end of the sentence before announcing it.
- When `done` arrives, any remaining text is announced, followed by "End of reply".
- Tool chips are announced once ("Checking your order"), not on every status change.
- Errors and the speed-limit notice are announced at once, as alerts. The countdown is announced when it starts and when it ends, not every second.
- The message list is marked up as a log of messages, and each message states who wrote it: "You", "Assistant" or the agent's display name.
- Each message carries its language (English or Hindi), so the screen reader uses the right voice.

### Contrast and size

- Text meets at least 4.5 : 1 against its background; the values are listed in section 12.
- Outlines of controls meet at least 3 : 1.
- Colour is never the only signal: chips have a label and an icon, and errors have text.
- The layout still works when text is enlarged to 200%.
- Buttons and other tap targets are at least 44 by 44 px.

### Reduced motion

When the customer's device asks for reduced motion:

- the typing dots become a still "Assistant is writing" label;
- sentences appear at once instead of being revealed word by word;
- the window opens without sliding, and the list jumps to the newest message without smooth scrolling.

---

## 14. Responsive behaviour

| Screen | `web-chat` | `agent-console` |
|---|---|---|
| Phone (narrower than 480 px **(A)**) | the window fills the whole screen as a sheet; the composer sits above the on-screen keyboard; the header has a clear Close button | not supported; agents work at a desk |
| Tablet (480 to 1,023 px **(A)**) | floating panel in the bottom corner, 380 px wide **(A)** | two columns: `HandoffQueue` and `ConversationPane`; `CustomerContextPanel` slides in from the side |
| Desktop (1,024 px and wider **(A)**) | floating panel, 380 px wide and up to 600 px tall **(A)** | three columns: `HandoffQueue`, `ConversationPane` with `ReplyBox`, `CustomerContextPanel` |

Other rules:

- Bubbles are at most 85% of the window's width, so it is easy to see who is speaking.
- Long words, order numbers and web addresses wrap instead of pushing the window wider.
- When the on-screen keyboard opens, the newest message stays visible.
- The window respects the safe areas of phones with rounded corners and notches.
- In the shop app's embedded view, the header's Close button returns the customer to the app screen they came from.

---

## 15. Performance budget

`web-chat` is a guest on the shop's pages. It must not make them slower.

| Item | Budget **(A)** | How we keep to it |
|---|---|---|
| Loader script (the chat button) | at most 10 KB compressed | plain script with no framework; loaded after the shop page has finished its own work |
| Chat window code | at most 100 KB compressed, loaded only on the first click of the chat button | lazy loading: React, the store, the stream reader and the components arrive only when wanted |
| `agent-console` first load | at most 250 KB compressed | each panel is a separate file; the resolve dialog loads when first opened |
| Fonts | 0 KB | system fonts only |
| Time from clicking the chat button to a usable text box | at most 1 second on a typical phone connection | small bundle; sign-in and conversation start run in parallel while the window opens |
| Screen updates during streaming | at most one per animation frame | `token` events are collected and drawn together |

Lazy loading the widget works in three steps:

1. The shop page loads only the tiny loader, which draws the chat button.
2. When the pointer moves over the button, or the button gets keyboard focus, the browser starts fetching the chat window code in the background.
3. On the click, the code is usually already there, so the window opens at once.

The build fails if a bundle grows past its budget, so a heavy new library is noticed at review time and not by customers.

Long conversations are also kept light: `MessageList` loads earlier messages page by page from `GET /conversations/{conversation_id}/messages` and only draws the messages near the visible area.

---

## 16. Front-end telemetry

The server measures how fast it answers. Only the browser can measure what the customer actually experienced, including the network on the way.

### Time to first token measured in the browser

- **Start:** the moment the customer presses Send (`sentAtMs`).
- **Stop:** the moment the first `token` text has been drawn (`firstTokenAtMs`).
- **Filed under:** the `trace_id` of that request, so the browser's number can be laid next to the server's own numbers (`messages.ttft_ms`, `messages.latency_ms`) for the same request.

How the browser's number finds the right `trace_id`:

1. The browser creates an `X-Request-Id` for every call and sends it as a header. The server echoes it on the reply.
2. The `trace_id` itself is created on our side when the request enters the system. Our logs store the `X-Request-Id` and the `trace_id` side by side.
3. The browser sends its measurement with that `X-Request-Id` and with the `message_id` from the `meta` event. `observability` uses the pair to attach the measurement to the trace of the same request.
4. When the browser already knows the `trace_id` (every problem-details error body carries it), it sends it directly as well.

In the table below, "request reference" means exactly this: the `X-Request-Id`, plus the `trace_id` when the browser has it.

If the browser's TTFT is much higher than the server's for the same `trace_id`, the time was lost on the network or in the browser, not in `chat-api`. Without the shared reference we could not tell.

### What is measured

| Measurement | When | Sent with |
|---|---|---|
| time to first token | first `token` drawn | request reference, `message_id`, `route_tier`, `cache_hit` |
| full reply time | `done` received | request reference, `message_id` |
| stream interrupted | connection lost before `done` | request reference, how much time had passed |
| reconnect made | rule 3 in section 9 | request reference, the last event number, whether it worked |
| error shown | any notice | request reference, `trace_id` from the error body, `code` |
| speed-limit notice shown | `rate_limited` | `code`, seconds from `Retry-After` |
| retry made | rules in section 9 | request reference, which rule |
| action decision | Confirm or Cancel pressed | `action_id`, decision, seconds taken |
| chat window load time | window ready for typing | app version |

Rules:

- Measurements go to `observability` through its browser monitoring agent **(A)**. No new API endpoint is needed.
- **No message text is ever sent as telemetry.** Only IDs, codes, counts and times. This keeps SLO-5 (no personal data in logs) true on the front end as well.
- The telemetry code loads after the chat window and can fail without affecting the chat.
- The dashboard shows browser TTFT next to server TTFT, split by tier, so SLO-2 is judged on what customers really see.

---

## 17. Testing

| Kind of test | What it checks | Examples |
|---|---|---|
| Unit tests (Vitest **(A)**) | pure logic | `streamReducer`: every event from section 6 produces the right state; the retry rules of section 9; the countdown |
| Stream parser tests | the wire format | an event split across two network pieces; a Hindi character split across pieces; an `error` event in the middle; a stream that ends without `done` |
| Component tests | one component with fake state | `ActionConfirmCard` locks its buttons after one press; `RateLimitNotice` shows the exact canonical message and unlocks at zero |
| Safe-rendering tests | section 11 | a list of script, markup and link payloads must all appear as harmless text; only allow-listed links become clickable |
| Contract tests | agreement with [openapi.yaml](openapi.yaml) | the generated client compiles; every error `code` in the specification has a row in section 8 |
| End-to-end tests (Playwright **(A)**) | whole journeys in a real browser against a fake stream server | ask a question and see streamed text; confirm a refund; get handed over; hit the speed limit and recover; lose the connection mid-reply and recover |
| Accessibility tests | section 13 | automatic checks in every build; a manual pass with a screen reader and keyboard only before each release |
| Visual tests | nothing moved by accident | screenshots of each component in each state, in English and Hindi, at phone and desktop sizes |
| Performance checks | section 15 | bundle sizes against the budget in every build |

A fake stream server is central to these tests. It can replay any recorded sequence of events at any speed, drop the connection at a chosen point, or answer with any error. That lets us test rare situations, such as a stream that breaks just before `done`, as often as we like.

---

## 18. Assumptions made in this document

These names and values are not fixed by the canonical reference. They are marked **(A)** above and must be confirmed.

| Assumption | Value |
|---|---|
| State store, build tool, test tools | Zustand, Vite, Vitest, Playwright |
| Folder and package names | as in section 3 |
| `web-chat` inside the shop app | embedded web view |
| How a browser measurement is tied to a `trace_id` | through the `X-Request-Id` the browser creates, and the `message_id` |
| Agent replies while handed over | loaded every 3 seconds |
| Stream timing | reconnect after 3 seconds; heartbeat after 15 silent seconds; connection treated as lost after 45 silent seconds |
| Retry numbers | 10-second wait for headers; 2 retries; 3 reconnect attempts; console reconnect up to 30 seconds |
| Quiet retry on `upstream_unavailable` | once, only if no text was shown |
| Access token lifetime, refresh token lifetime and refresh lead time | 15 minutes; 8 hours; about 1 minute before expiry |
| Staff session length | 8 hours |
| Link allow-list examples | `shop.example`, `help.shop.example` |
| Neutral colours, type sizes, spacing, radius | as in section 12 |
| Screen-size breakpoints and panel size | 480 px, 1,024 px; 380 by 600 px |
| Performance budgets | 10 KB loader; 100 KB chat window; 250 KB console; 1 second to a usable text box |
| Telemetry transport | the browser monitoring agent of `observability` |

---

## Related documents

- [00-index.md](00-index.md) — map of the whole package
- [_canonical-reference.md](_canonical-reference.md) — event names, error codes, limits and colours used here
- [02-hld-high-level-design.md](02-hld-high-level-design.md) — where the two front ends sit in the system
- [06-api-specification.md](06-api-specification.md) — every endpoint, event and error in detail
- [openapi.yaml](openapi.yaml) — the machine-readable contract the API client is generated from
- [08-sequence-diagrams.md](08-sequence-diagrams.md) — step-by-step flows for chat, refund confirmation and handover
- [09-traffic-management-and-capacity.md](09-traffic-management-and-capacity.md) — the speed limits and budgets behind `rate_limited` and `quota_exceeded`
- [11-security-architecture.md](11-security-architecture.md) — sign-in, token lifetimes and why model output is untrusted
- [14-non-functional-requirements.md](14-non-functional-requirements.md) — SLO-1 and SLO-2, accessibility and performance targets
- [15-implementation-roadmap.md](15-implementation-roadmap.md) — in which phase each component is built
- [16-architecture-decision-records.md](16-architecture-decision-records.md) — ADR-014 (Server-Sent Events) and ADR-022 (sentence-by-sentence checks)
- [diagrams/ARCHITECTURE.md](diagrams/ARCHITECTURE.md) — the full set of architecture diagrams
