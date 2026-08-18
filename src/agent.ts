import { processItem } from "./core.js";

export interface PostPlan {
  posts: { platform: string; text: string; scheduledTime: string }[];
  hashtags: string[];
}

export async function plan(topic: string, platforms: string[], count = 3): Promise<PostPlan> {
  const result = await processItem(topic, { platforms, count });
  return result.result as PostPlan;
}

export async function run(args: any): Promise<any> {
  const result = await processItem(args.topic, { platforms: args.platforms, count: args.count || 3 });
  return { configured: true, ...result };
}
