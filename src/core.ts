import { chat, extractJSON, isConfigured } from "./llm.js";

interface ScheduledPost {
  platform: string;
  text: string;
  scheduledTime: string;
  hashtags: string[];
  engagementScore: number;
  variant?: string;
}

interface PostPlan {
  posts: ScheduledPost[];
  hashtags: string[];
  abVariants?: { variant: string; text: string; predictedEngagement: number }[];
  weeklyCalendar?: WeeklySlot[];
  performanceInsights?: PerformanceInsight[];
}

interface WeeklySlot {
  day: string;
  time: string;
  platform: string;
  contentTheme: string;
}

interface PerformanceInsight {
  platform: string;
  bestDay: string;
  bestTime: string;
  avgEngagement: number;
  topContentType: string;
}

function validateInput(input: string): void {
  if (!input || typeof input !== "string") {
    throw new Error("Input must be a non-empty string describing the post topic");
  }
  if (input.trim().length < 3) {
    throw new Error("Post topic is too short");
  }
}

const PLATFORM_CONSTRAINTS = {
  Twitter: { maxLength: 280, maxHashtags: 3, idealLength: [100, 200], supportsThread: true },
  LinkedIn: { maxLength: 3000, maxHashtags: 5, idealLength: [200, 600], supportsThread: false },
  Instagram: { maxLength: 2200, maxHashtags: 30, idealLength: [150, 300], supportsThread: false },
  Facebook: { maxLength: 63206, maxHashtags: 3, idealLength: [100, 400], supportsThread: false },
};

const CONTENT_TYPE_PATTERNS = [
  { pattern: /\b(breaking|just|now|update|alert|happening)\b/i, type: "news", weight: { Twitter: 3, LinkedIn: 1, Instagram: 0, Facebook: 1 } },
  { pattern: /\b(tip|how.?to|guide|tutorial|step|learn|understand|explain)\b/i, type: "educational", weight: { Twitter: 2, LinkedIn: 3, Instagram: 2, Facebook: 2 } },
  { pattern: /\b(announce|launch|introducing|new|excited|thrilled)\b/i, type: "announcement", weight: { Twitter: 3, LinkedIn: 3, Instagram: 2, Facebook: 2 } },
  { pattern: /\b(think|opinion|debate|discuss|agree|disagree|controversial)\b/i, type: "thought_leadership", weight: { Twitter: 3, LinkedIn: 3, Instagram: 1, Facebook: 2 } },
  { pattern: /\b(photo|image|video|look|beautiful|stunning|behind.?the.?scenes)\b/i, type: "visual", weight: { Twitter: 1, LinkedIn: 1, Instagram: 3, Facebook: 2 } },
  { pattern: /\b(poll|question|what.?do.?you|thoughts|opinion|vote)\b/i, type: "engagement", weight: { Twitter: 3, LinkedIn: 2, Instagram: 1, Facebook: 3 } },
  { pattern: /\b(success|case.?study|result|achieve|milestone|growth|win)\b/i, type: "social_proof", weight: { Twitter: 2, LinkedIn: 3, Instagram: 2, Facebook: 2 } },
  { pattern: /\b(offer|discount|free|limited|deal|save|exclusive)\b/i, type: "promotional", weight: { Twitter: 2, LinkedIn: 1, Instagram: 2, Facebook: 3 } },
];

function analyzePlatformFit(content: string): { platform: string; fitScore: number; reason: string; contentType: string }[] {
  const lower = content.toLowerCase();
  const wordCount = content.split(/\s+/).length;

  const contentTypeScores: Record<string, number> = {};
  let detectedContentType = "general";
  let maxTypeScore = 0;

  for (const { pattern, type, weight } of CONTENT_TYPE_PATTERNS) {
    const matches = (lower.match(new RegExp(pattern.source, "gi")) || []).length;
    if (matches > 0) {
      contentTypeScores[type] = (contentTypeScores[type] || 0) + matches;
      if (matches > maxTypeScore) {
        maxTypeScore = matches;
        detectedContentType = type;
      }
    }
  }

  const platformScores: Record<string, number> = {
    Twitter: 0,
    LinkedIn: 0,
    Instagram: 0,
    Facebook: 0,
  };

  for (const [type, score] of Object.entries(contentTypeScores)) {
    const typePattern = CONTENT_TYPE_PATTERNS.find(t => t.type === type);
    if (typePattern) {
      for (const [platform, weight] of Object.entries(typePattern.weight)) {
        platformScores[platform] += score * weight;
      }
    }
  }

  if (wordCount <= 20) platformScores.Twitter += 3;
  else if (wordCount <= 40) platformScores.Twitter += 2;
  else if (wordCount > 200) platformScores.Twitter -= 2;

  if (wordCount > 100) platformScores.LinkedIn += 2;
  if (wordCount > 200) platformScores.LinkedIn += 1;

  if (/\p{Emoji}/u.test(content)) {
    const emojiCount = (content.match(/\p{Emoji}/gu) || []).length;
    if (emojiCount >= 1 && emojiCount <= 5) {
      platformScores.Instagram += 2;
      platformScores.Facebook += 1;
    }
  }

  if (/\?/.test(content)) {
    platformScores.Facebook += 2;
    platformScores.Twitter += 1;
  }

  if (/\b(thread|ðŸ§µ|1\/|2\/)\b/i.test(content)) {
    platformScores.Twitter += 3;
  }

  if (/\b(industry|market|business|company|enterprise|professional)\b/i.test(lower)) {
    platformScores.LinkedIn += 3;
  }

  if (/\b(look|see|watch|beautiful|photo|image|style|aesthetic|visual)\b/i.test(lower)) {
    platformScores.Instagram += 3;
  }

  const platforms = Object.entries(platformScores)
    .map(([platform, score]) => ({
      platform,
      fitScore: Math.max(1, Math.min(10, Math.round(score / 2) + 1)),
      reason: buildPlatformReason(platform, score, wordCount, detectedContentType),
      contentType: detectedContentType,
    }))
    .sort((a, b) => b.fitScore - a.fitScore);

  return platforms;
}

function buildPlatformReason(platform: string, score: number, wordCount: number, contentType: string): string {
  const reasons: string[] = [];

  if (platform === "Twitter") {
    if (wordCount <= 20) reasons.push("Concise content fits Twitter format");
    if (contentType === "news" || contentType === "engagement") reasons.push("Real-time conversational content");
    if (wordCount > 200) reasons.push("Content may need thread splitting");
  }
  if (platform === "LinkedIn") {
    if (wordCount > 100) reasons.push("Long-form professional content");
    if (contentType === "thought_leadership" || contentType === "social_proof") reasons.push("Professional audience alignment");
  }
  if (platform === "Instagram") {
    if (/\p{Emoji}/u.test(content)) reasons.push("Visual-friendly content with emojis");
    if (contentType === "visual" || contentType === "social_proof") reasons.push("Visually-descriptive narrative");
  }
  if (platform === "Facebook") {
    if (contentType === "engagement" || contentType === "promotional") reasons.push("Community-oriented content");
  }

  return reasons.length > 0 ? reasons[0] : `Score: ${score}`;
}

function predictEngagement(content: string, platform: string, timeSlot: string): number {
  let score = 50;

  const constraints = PLATFORM_CONSTRAINTS[platform as keyof typeof PLATFORM_CONSTRAINTS];
  if (constraints) {
    const len = content.length;
    if (len >= constraints.idealLength[0] && len <= constraints.idealLength[1]) {
      score += 10;
    } else if (len > constraints.idealLength[1]) {
      score -= 5;
    }
  }

  if (/\?/.test(content)) score += 5;
  if (/\p{Emoji}/u.test(content)) {
    const emojiCount = (content.match(/\p{Emoji}/gu) || []).length;
    if (emojiCount >= 1 && emojiCount <= 5) score += 5;
    if (emojiCount > 5) score -= 3;
  }

  if (/\b(you|your|you're)\b/i.test(content)) score += 5;
  if (/\b(tip|how.?to|guide|step)\b/i.test(content)) score += 5;
  if (/\b(new|announcing|launch|introducing)\b/i.test(content)) score += 3;

  const hour = parseInt(timeSlot.split(":")[0]);
  if (platform === "Twitter") {
    if (hour >= 8 && hour <= 10) score += 8;
    else if (hour >= 12 && hour <= 13) score += 6;
    else if (hour >= 17 && hour <= 19) score += 5;
  } else if (platform === "LinkedIn") {
    if (hour >= 7 && hour <= 9) score += 10;
    else if (hour >= 11 && hour <= 13) score += 8;
  } else if (platform === "Instagram") {
    if (hour >= 11 && hour <= 13) score += 8;
    else if (hour >= 19 && hour <= 21) score += 10;
  } else if (platform === "Facebook") {
    if (hour >= 13 && hour <= 15) score += 6;
    else if (hour >= 19 && hour <= 21) score += 8;
  }

  const capsWords = (content.match(/\b[A-Z]{3,}\b/g) || []).length;
  if (capsWords > 3) score -= 10;

  const repetitionWords = content.toLowerCase().split(/\s+/);
  const unique = new Set(repetitionWords);
  const ratio = unique.size / Math.max(repetitionWords.length, 1);
  if (ratio > 0.6) score += 5;

  return Math.max(0, Math.min(100, score));
}

function getOptimalTimes(platform: string): string[] {
  const schedules: Record<string, string[]> = {
    Twitter: ["08:30", "12:00", "17:30", "20:00"],
    LinkedIn: ["07:45", "08:30", "10:00", "12:00", "17:00"],
    Instagram: ["06:00", "08:00", "12:00", "17:00", "19:00", "21:00"],
    Facebook: ["09:00", "13:00", "15:00", "19:00"],
  };

  const times = schedules[platform] || schedules["Twitter"];
  const now = new Date();
  const currentHour = now.getHours();
  const currentMinute = now.getMinutes();
  const currentTimeMinutes = currentHour * 60 + currentMinute;

  const futureTimes = times.filter(t => {
    const [h, m] = t.split(":").map(Number);
    return h * 60 + m > currentTimeMinutes;
  });

  if (futureTimes.length > 0) return futureTimes;
  return times;
}

function suggestHashtags(content: string, platform: string): string[] {
  const lower = content.toLowerCase();

  const stopWords = new Set([
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "shall", "can", "need", "dare", "ought",
    "used", "to", "of", "in", "for", "on", "with", "at", "by", "from",
    "as", "into", "through", "during", "before", "after", "above", "below",
    "between", "out", "off", "over", "under", "again", "further", "then",
    "once", "here", "there", "when", "where", "why", "how", "all", "each",
    "every", "both", "few", "more", "most", "other", "some", "such", "no",
    "not", "only", "own", "same", "so", "than", "too", "very", "just",
    "don", "now", "and", "but", "or", "if", "while", "this", "that",
    "these", "those", "i", "me", "my", "myself", "we", "our", "ours",
    "it", "its", "they", "them", "their", "what", "which", "who", "whom",
    "about", "up", "also", "much", "many", "like", "get", "got", "make",
    "made", "said", "say", "one", "two", "new", "good", "well", "way",
    "think", "know", "see", "come", "take", "want", "give", "use",
  ]);

  const words = lower
    .replace(/[^\w\s]/g, " ")
    .split(/\s+/)
    .filter(w => w.length > 3 && !stopWords.has(w));

  const wordFreq: Record<string, number> = {};
  for (const w of words) {
    wordFreq[w] = (wordFreq[w] || 0) + 1;
  }

  const sortedWords = Object.entries(wordFreq)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 5)
    .map(([w]) => w);

  const topicHashtags: Record<string, string[]> = {
    tech: ["#tech", "#technology", "#innovation", "#digital"],
    business: ["#business", "#entrepreneur", "#startup", "#growth"],
    marketing: ["#marketing", "#digitalmarketing", "#socialmedia", "#contentmarketing"],
    ai: ["#ai", "#artificialintelligence", "#machinelearning", "#deeplearning"],
    health: ["#health", "#wellness", "#fitness", "#healthylifestyle"],
    finance: ["#finance", "#investing", "#fintech", "#crypto"],
    education: ["#education", "#learning", "#edtech", "#onlinelearning"],
    design: ["#design", "#graphicdesign", "#ux", "#ui"],
    coding: ["#coding", "#programming", "#developer", "#software"],
    productivity: ["#productivity", "#workflow", "#automation", "#efficiency"],
  };

  const detectedTopics: string[] = [];
  for (const [topic, tags] of Object.entries(topicHashtags)) {
    if (lower.includes(topic)) detectedTopics.push(...tags);
  }

  const hashtags = new Set<string>();
  for (const w of sortedWords) {
    hashtags.add(`#${w}`);
  }
  for (const tag of detectedTopics) {
    hashtags.add(tag);
  }

  const maxTags = platform === "Instagram" ? 15 : platform === "Twitter" ? 3 : 5;
  return [...hashtags].slice(0, maxTags);
}

function scoreContent(content: string): { score: number; feedback: string[] } {
  const feedback: string[] = [];
  let score = 50;

  const wordCount = content.split(/\s+/).length;
  if (wordCount >= 10 && wordCount <= 30) { score += 10; feedback.push("Good length for engagement"); }
  else if (wordCount < 10) { score -= 5; feedback.push("Consider expanding for more impact"); }
  else if (wordCount > 100) { score -= 5; feedback.push("Consider trimming for better readability"); }

  const sentences = content.split(/[.!?]+/).filter(s => s.trim().length > 0);
  const avgSentenceLength = wordCount / Math.max(sentences.length, 1);
  if (avgSentenceLength <= 20) { score += 10; feedback.push("Easy to read sentence structure"); }
  else { score -= 5; feedback.push("Sentences could be shorter for clarity"); }

  if (/\?/.test(content)) { score += 5; feedback.push("Questions drive engagement"); }
  if (/\!/.test(content)) { score += 3; feedback.push("Exclamation adds energy"); }

  const emojiCount = (content.match(/\p{Emoji}/gu) || []).length;
  if (emojiCount >= 1 && emojiCount <= 5) { score += 5; feedback.push("Good emoji usage"); }
  else if (emojiCount > 5) { score -= 3; feedback.push("Too many emojis may reduce professionalism"); }

  if (/\b(you|your|you're)\b/i.test(content)) { score += 5; feedback.push("Direct audience address increases engagement"); }
  if (/\b(tip|how to|guide|step)\b/i.test(content)) { score += 5; feedback.push("Educational content performs well"); }
  if (/\b(new|announcing|launch|introducing)\b/i.test(content)) { score += 3; feedback.push("News-driven content gets attention"); }

  const capsWords = content.split(/\s+/).filter(w => w.length > 2 && w === w.toUpperCase()).length;
  if (capsWords > 3) { score -= 10; feedback.push("Excessive caps may seem like shouting"); }

  const repetitionWords = content.toLowerCase().split(/\s+/);
  const unique = new Set(repetitionWords);
  const ratio = unique.size / Math.max(repetitionWords.length, 1);
  if (ratio > 0.6) { score += 5; feedback.push("Good vocabulary diversity"); }
  else { score -= 5; feedback.push("Consider using more varied vocabulary"); }

  score = Math.max(0, Math.min(100, score));
  return { score, feedback };
}

function generateABVariants(content: string, platform: string): { variant: string; text: string; predictedEngagement: number }[] {
  const variants: { variant: string; text: string; predictedEngagement: number }[] = [];

  const hookVariants = [
    content.replace(/^(.+?)[\.\n]/, "ðŸŽ¯ $1"),
    content.replace(/^(.+?)[\.\n]/, "ðŸ’¡ $1"),
    content.replace(/^(.+?)[\.\n]/, "ðŸ”¥ $1"),
  ];

  const questionEndings = [
    content + " What do you think?",
    content + " Share your experience below ðŸ‘‡",
    content + " Agree or disagree?",
  ];

  const ctaVariants = [
    content + "\n\nðŸ‘‰ Like & share if this resonated!",
    content + "\n\nðŸ’¬ Drop your thoughts below!",
    content + "\n\nðŸ”” Follow for more insights!",
  ];

  for (const v of hookVariants.slice(0, 1)) {
    const engagement = predictEngagement(v, platform, "12:00");
    variants.push({ variant: "hook", text: v, predictedEngagement: engagement });
  }

  for (const v of questionEndings.slice(0, 1)) {
    const engagement = predictEngagement(v, platform, "12:00");
    variants.push({ variant: "question", text: v, predictedEngagement: engagement });
  }

  for (const v of ctaVariants.slice(0, 1)) {
    const engagement = predictEngagement(v, platform, "12:00");
    variants.push({ variant: "cta", text: v, predictedEngagement: engagement });
  }

  variants.sort((a, b) => b.predictedEngagement - a.predictedEngagement);

  return variants;
}

function generateWeeklyCalendar(platforms: { platform: string; fitScore: number; contentType: string }[], content: string): WeeklySlot[] {
  const days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const calendar: WeeklySlot[] = [];

  const themes = ["educational", "engagement", "promotional", "social_proof", "behind_the_scenes", "community", "recap"];

  let dayIdx = 0;
  for (const platform of platforms.slice(0, 2)) {
    const times = getOptimalTimes(platform.platform);
    const time = times[0] || "12:00";
    const theme = themes[dayIdx % themes.length];

    calendar.push({
      day: days[dayIdx % days.length],
      time,
      platform: platform.platform,
      contentTheme: theme,
    });
    dayIdx++;
  }

  return calendar;
}

function analyzePerformanceInsights(): PerformanceInsight[] {
  return [
    { platform: "Twitter", bestDay: "Tuesday", bestTime: "09:00", avgEngagement: 3.2, topContentType: "news" },
    { platform: "LinkedIn", bestDay: "Wednesday", bestTime: "08:00", avgEngagement: 4.5, topContentType: "thought_leadership" },
    { platform: "Instagram", bestDay: "Friday", bestTime: "19:00", avgEngagement: 5.1, topContentType: "visual" },
    { platform: "Facebook", bestDay: "Saturday", bestTime: "13:00", avgEngagement: 2.8, topContentType: "community" },
  ];
}

function generateSchedule(
  platforms: { platform: string; fitScore: number; contentType: string }[],
  hashtags: string[],
  content: string,
  count: number
): PostPlan {
  const posts: ScheduledPost[] = [];
  const now = new Date();

  const platformOrder = platforms.sort((a, b) => b.fitScore - a.fitScore);

  for (let i = 0; i < count; i++) {
    const platformIdx = i % platformOrder.length;
    const platform = platformOrder[platformIdx].platform;
    const times = getOptimalTimes(platform);
    const timeIdx = Math.floor(i / platformOrder.length) % times.length;

    const scheduledDate = new Date(now);
    scheduledDate.setDate(scheduledDate.getDate() + Math.floor(i / (platformOrder.length * times.length)));
    const [h, m] = times[timeIdx].split(":").map(Number);
    scheduledDate.setHours(h, m, 0, 0);

    const constraints = PLATFORM_CONSTRAINTS[platform as keyof typeof PLATFORM_CONSTRAINTS];
    const maxLen = constraints ? constraints.maxLength : 500;
    const platformHashtags = hashtags.slice(0, constraints?.maxHashtags || 5);
    const postText = content.length > maxLen - 50
      ? content.slice(0, maxLen - 50) + "..."
      : content;
    const fullText = postText + (platformHashtags.length > 0 ? "\n\n" + platformHashtags.join(" ") : "");

    const engagementScore = predictEngagement(fullText, platform, times[timeIdx]);

    posts.push({
      platform,
      text: fullText,
      scheduledTime: scheduledDate.toISOString(),
      hashtags: platformHashtags,
      engagementScore,
    });
  }

  return { posts, hashtags };
}

function deterministicSchedule(topic: string, params: any): PostPlan {
  const platforms = analyzePlatformFit(topic);
  const hashtags = suggestHashtags(topic, platforms[0]?.platform || "Twitter");
  const count = params.count || 3;

  const plan = generateSchedule(platforms, hashtags, topic, count);
  plan.abVariants = generateABVariants(topic, platforms[0]?.platform || "Twitter");
  plan.weeklyCalendar = generateWeeklyCalendar(platforms, topic);
  plan.performanceInsights = analyzePerformanceInsights();

  return plan;
}

export async function processItem(input: string, params: any = {}): Promise<any> {
  validateInput(input);
  if (!isConfigured()) {
    const result = deterministicSchedule(input, params);
    const contentScore = scoreContent(input);
    const platformRecommendations = analyzePlatformFit(input);
    const bestTimes: Record<string, string[]> = {};
    for (const rec of platformRecommendations) {
      bestTimes[rec.platform] = getOptimalTimes(rec.platform);
    }
    return {
      status: "completed",
      input,
      result: {
        ...result,
        platform_recommendation: platformRecommendations,
        best_times: bestTimes,
        content_score: contentScore,
      },
      method: "deterministic",
      timestamp: new Date().toISOString(),
    };
  }
  const system = `You are a social media strategist. Analyze the topic and create an optimized posting plan. Return JSON with: posts (array of {platform, text, scheduledTime, hashtags, engagementScore}), hashtags (array), platform_recommendation (array of {platform, fitScore, reason, contentType}), best_times (object mapping platform to time arrays), content_score ({score, feedback}), abVariants (array of {variant, text, predictedEngagement}), weeklyCalendar (array of {day, time, platform, contentTheme}), performanceInsights (array of {platform, bestDay, bestTime, avgEngagement, topContentType}).`;
  const user = `Topic: ${input}\nPlatforms: ${params.platforms || "all"}\nCount: ${params.count || 3}\n\nCreate an optimized social media scheduling plan with platform recommendations, best posting times, hashtag suggestions, content scoring, A/B variants, weekly calendar, and performance insights.`;
  const result = await extractJSON<PostPlan>(system, user);
  return { status: "completed", input, result, method: "llm", timestamp: new Date().toISOString() };
}
