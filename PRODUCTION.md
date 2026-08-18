# social-media-scheduler-agent

AI agent for optimal social media post scheduling

## Quick Start

```bash
npm install
cp .env.example .env
# Edit .env with your credentials
npm run dev
```

## Environment Variables

| Variable | Required |
|----------|----------|
| `OPENAI_API_KEY` | Required |

Copy `.env.example` to `.env` and fill in values.


## Tools

- **create_schedule** — Create an optimized posting schedule
- **get_best_times** — Get best posting times for a platform

## Docker

```bash
docker build -t social-media-scheduler-agent .
docker run -p 8080:8080 --env-file .env social-media-scheduler-agent
```

## Health Check

```bash
curl http://localhost:8080/health
```

## API

Connect via MCP protocol:
- **SSE endpoint:** `http://localhost:8080/sse`
- **Message endpoint:** `http://localhost:8080/message`

## License

MIT
