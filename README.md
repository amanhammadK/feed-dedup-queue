# Social Media Scheduler Agent

<p align="center">
  <img src="https://img.shields.io/badge/version-1.0.0-blue.svg" alt="Version">
  <img src="https://img.shields.io/badge/license-MIT-green.svg" alt="License">
  <img src="https://img.shields.io/badge/node-20.x-brightgreen.svg" alt="Node.js">
  <img src="https://img.shields.io/badge/typescript-strict-yellow.svg" alt="TypeScript">
  <img src="https://img.shields.io/badge/MCP-Server-orange.svg" alt="MCP">
  <img src="https://img.shields.io/badge/platforms-4--platforms-blueviolet.svg" alt="Platforms">
</p>

<p align="center">
  <b>AI-Powered Social Media Content Planning and Scheduling</b><br>
  <i>Platform-aware content optimization, engagement prediction, hashtag generation, A/B variants, and optimal posting schedules.</i>
</p>

---

## What It Does

Social Media Scheduler Agent is an MCP server that generates optimized social media posting plans. It analyzes a topic, determines the best platforms for the content, generates platform-adapted posts with hashtags, predicts engagement scores, and creates a posting schedule with optimal times.

### Core Capabilities

| Capability | Description |
|-----------|-------------|
| Platform Fit Analysis | Scores content fit for Twitter, LinkedIn, Instagram, and Facebook |
| Content Adaptation | Respects per-platform character limits and formatting conventions |
| Engagement Prediction | Scores posts on a 0-100 scale based on content, timing, and platform |
| Hashtag Generation | Topic-aware hashtag suggestions, capped per platform |
| A/B Variants | Generates hook, question, and CTA variants with predicted engagement |
| Weekly Calendar | Produces a 7-day content calendar with themes and optimal times |
| Performance Insights | Best day, best time, average engagement, and top content type per platform |
| Content Scoring | Feedback on length, readability, emoji usage, and vocabulary diversity |

---

## Architecture

```
┌──────────────────────────────────────────────────┐
│              MCP Client / Host                    │
└─────────────────────┬────────────────────────────┘
                      │ MCP Protocol
┌─────────────────────▼────────────────────────────┐
│      Social Media Scheduler Agent                 │
│                                                   │
│  ┌──────────────┐  ┌──────────────────────────┐  │
│  │  Platform     │  │  Content Type            │  │
│  │  Fit Scorer   │  │  Detector                │  │
│  └──────┬───────┘  └──────────┬───────────────┘  │
│         │                     │                  │
│  ┌──────▼─────────────────────▼──────────────┐   │
│  │  Schedule Generator                       │   │
│  │  + Optimal time selection per platform     │   │
│  │  + Character limit enforcement             │   │
│  │  + Hashtag generation                      │   │
│  │  + Engagement scoring                      │   │
│  │  + A/B variant generation                  │   │
│  │  + Weekly calendar + performance insights  │   │
│  └───────────────────────────────────────────┘   │
└──────────────────────────────────────────────────┘
```

---

## Quick Start

### Prerequisites

- Node.js 18+
- npm

### Installation

```bash
git clone https://github.com/your-org/social-media-scheduler-agent.git
cd social-media-scheduler-agent
npm install
cp .env.example .env
```

### Run the Server

```bash
npm run build
npm start
```

SSE endpoint: `http://localhost:8080/sse`

---

## MCP Tool

### `plan_posts`

Generate social posts and a posting schedule.

**Input:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `topic` | string | Yes | Campaign topic or content theme |
| `platforms` | string | No | Comma-separated platforms (default: all) |
| `count` | number | No | Number of posts to generate (default: 3) |

**Output:**

```json
{
  "status": "completed",
  "result": {
    "posts": [
      {
        "platform": "LinkedIn",
        "text": "We are excited to announce our new AI-powered analytics dashboard...\n\n#analytics #ai #business",
        "scheduledTime": "2026-08-16T08:30:00Z",
        "hashtags": ["#analytics", "#ai", "#business"],
        "engagementScore": 72
      }
    ],
    "hashtags": ["#analytics", "#ai", "#business", "#data", "#product"],
    "platform_recommendation": [
      { "platform": "LinkedIn", "fitScore": 9, "reason": "Long-form professional content", "contentType": "announcement" },
      { "platform": "Twitter", "fitScore": 7, "reason": "Concise content fits Twitter format", "contentType": "news" }
    ],
    "best_times": {
      "LinkedIn": ["07:45", "08:30", "10:00", "12:00", "17:00"],
      "Twitter": ["08:30", "12:00", "17:30", "20:00"]
    },
    "content_score": { "score": 78, "feedback": ["Good length for engagement", "Questions drive engagement"] },
    "abVariants": [
      { "variant": "hook", "text": "Target We are excited to announce...", "predictedEngagement": 75 },
      { "variant": "question", "text": "... What do you think?", "predictedEngagement": 73 },
      { "variant": "cta", "text": "... Like and share if this resonated!", "predictedEngagement": 70 }
    ],
    "weeklyCalendar": [
      { "day": "Monday", "time": "08:30", "platform": "LinkedIn", "contentTheme": "educational" }
    ],
    "performanceInsights": [
      { "platform": "Twitter", "bestDay": "Tuesday", "bestTime": "09:00", "avgEngagement": 3.2, "topContentType": "news" }
    ]
  }
}
```

---

## Platform Constraints

| Platform | Max Length | Max Hashtags | Ideal Length | Thread Support |
|----------|-----------|-------------|-------------|----------------|
| Twitter | 280 | 3 | 100-200 chars | Yes |
| LinkedIn | 3,000 | 5 | 200-600 chars | No |
| Instagram | 2,200 | 30 | 150-300 chars | No |
| Facebook | 63,206 | 3 | 100-400 chars | No |

## Optimal Posting Times

| Platform | Best Times |
|----------|-----------|
| Twitter | 08:30, 12:00, 17:30, 20:00 |
| LinkedIn | 07:45, 08:30, 10:00, 12:00, 17:00 |
| Instagram | 06:00, 08:00, 12:00, 17:00, 19:00, 21:00 |
| Facebook | 09:00, 13:00, 15:00, 19:00 |

## Content Type Detection

The agent detects content types from topic text and maps them to platform strengths:

- **News** (breaking, update, alert) -- favors Twitter
- **Educational** (tip, how-to, guide) -- favors LinkedIn
- **Announcement** (launch, introduce) -- favors Twitter and LinkedIn
- **Thought Leadership** (opinion, debate) -- favors Twitter and LinkedIn
- **Visual** (photo, video, look) -- favors Instagram
- **Engagement** (poll, question) -- favors Twitter and Facebook
- **Social Proof** (success, case study) -- favors LinkedIn
- **Promotional** (discount, offer) -- favors Facebook

---

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `OPENAI_API_KEY` | -- | OpenAI API key (enables LLM mode) |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | LLM API base URL |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model name |
| `PORT` | `8080` | Server port |

---

## Testing

```bash
npm test
```

---

## Development

| Command | Description |
|---------|-------------|
| `npm run dev` | Start with watch mode (tsx) |
| `npm run build` | Compile TypeScript |
| `npm start` | Run compiled output |
| `npm test` | Run test suite |

---

## License

MIT
