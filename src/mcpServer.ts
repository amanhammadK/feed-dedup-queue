import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { z } from "zod";
import { run } from "./agent.js";

export const server = new Server(
  { name: "social-media-scheduler-agent", version: "1.0.0" },
  { capabilities: { tools: {} } }
);

server.setRequestHandler("list_tools", async () => ({
  tools: [
    {
      name: "plan_posts",
      description: "Generate social posts and a posting schedule",
      inputSchema: {
        type: "object",
        properties: {
          topic: { type: "string", description: "Campaign topic" },
          platforms: { type: "string", description: "Comma-separated platforms" },
          count: { type: "number", description: "Number of posts" },
        },
        required: ["topic"],
      },
    },
  ],
}));

server.setRequestHandler("call_tool", async (request) => {
  const { name, arguments: args } = request.params;
  if (name === "plan_posts") {
    const result = await run(args);
    return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
  }
  throw new Error("Unknown tool");
});
