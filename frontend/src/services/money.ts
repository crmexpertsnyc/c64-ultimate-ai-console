/** "7¢", "under 0.1¢", "$1.25": small AI costs in a form people can read. */
export function money(usd: number): string {
  if (usd <= 0) return '0¢'
  if (usd < 0.001) return 'under 0.1¢'
  if (usd < 0.01) return `${(usd * 100).toFixed(1)}¢`
  if (usd < 0.995) return `${Math.round(usd * 100)}¢`
  return `$${usd.toFixed(2)}`
}

export const CLAUDE_MODELS: Record<string, string> = {
  'claude-opus-5-6': 'Claude Opus 5.6',
  'claude-sonnet-5-6': 'Claude Sonnet 5.6',
  'claude-haiku-5-5': 'Claude Haiku 5.5',
}
export const modelName = (id: string) => CLAUDE_MODELS[id] ?? id
