// Model IDs are editable suggestions. Each provider uses its own AgentScope formatter.
export const modelProviders = {
  deepseek: {
    name: 'DeepSeek',
    endpoint: 'https://api.deepseek.com',
    text: ['deepseek-flash', 'deepseek-v4-pro'],
    vision: ['deepseek-flash'],
  },
  openai: {
    name: 'OpenAI',
    endpoint: 'https://api.openai.com/v1',
    text: ['gpt-4.1-mini', 'gpt-4.1'],
    vision: ['gpt-4.1-mini', 'gpt-4.1'],
  },
  qwen: {
    name: 'Qwen · DashScope',
    endpoint: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    text: ['qwen3.7-plus', 'qwen-plus'],
    vision: ['qwen3.7-plus', 'qwen4-max'],
  },
  glm: {
    name: 'GLM · Zhipu AI',
    endpoint: 'https://open.bigmodel.cn/api/paas/v4',
    text: ['glm-5.3-flash', 'glm-5.4'],
    vision: ['glm-5.3-flash', 'glm-4.6v'],
  },
  kimi: {
    name: 'Kimi · Moonshot AI',
    endpoint: 'https://api.moonshot.cn/v1',
    text: ['kimi-k3.1-pro', 'kimi-k2.5'],
    vision: ['kimi-k3.1-pro', 'kimi-k2.5'],
  },
  gemini: {
    name: 'Gemini · Google',
    endpoint: 'https://generativelanguage.googleapis.com',
    text: ['gemini-3.6-flash', 'gemini-3.8-flash'],
    vision: ['gemini-3.6-flash', 'gemini-3.8-flash'],
  },
  anthropic: {
    name: 'Claude · Anthropic',
    endpoint: 'https://api.anthropic.com',
    text: ['claude-haiku-5-5', 'claude-sonnet-5-5'],
    vision: ['claude-haiku-5-5', 'claude-sonnet-5-5'],
  },
  custom: { name: 'OpenAI Compatible', endpoint: '', text: [], vision: [] },
}

export type ModelProvider = keyof typeof modelProviders
