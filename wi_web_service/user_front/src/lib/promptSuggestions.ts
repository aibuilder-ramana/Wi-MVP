// Presentation uses the category to pick a default icon. Keep IDs stable across copy edits.
export type PromptSuggestion = {
  id: string;
  category: string;
  label: string;
  prompt: string;
  enabled: boolean;
};

export const firstIdeas = ["compare-colleges", "switch-careers", "plan-for-taxes", "find-the-right-person"];

export const promptSuggestions: PromptSuggestion[] = [
  {
    id: "compare-colleges", category: "education", label: "Compare colleges", enabled: true,
    prompt: "How should I compare two colleges when one costs more but offers better career opportunities?",
  },
  {
    id: "choose-a-major", category: "education", label: "Choose a major", enabled: true,
    prompt: "How can I choose a college major that matches my interests and career goals?",
  },
  {
    id: "study-abroad", category: "education", label: "Study abroad", enabled: true,
    prompt: "What should I consider before deciding to study abroad?",
  },
  {
    id: "switch-careers", category: "career", label: "Switch careers", enabled: true,
    prompt: "I'm considering a career change. How can I explore my options before leaving my current job?",
  },
  {
    id: "evaluate-a-job-offer", category: "career", label: "Evaluate a job offer", enabled: true,
    prompt: "How should I evaluate a new job offer against my current job?",
  },
  {
    id: "negotiate-my-salary", category: "career", label: "Negotiate my salary", enabled: true,
    prompt: "How can I prepare for a salary negotiation?",
  },
  {
    id: "plan-for-taxes", category: "finance", label: "Plan for taxes", enabled: true,
    prompt: "What should I consider when planning my taxes this year?",
  },
  {
    id: "buy-my-first-home", category: "finance", label: "Buy my first home", enabled: true,
    prompt: "How can I decide whether I'm financially ready to buy my first home?",
  },
  {
    id: "plan-for-retirement", category: "finance", label: "Plan for retirement", enabled: true,
    prompt: "How can I assess whether I'm saving enough for retirement?",
  },
  {
    id: "ask-about-a-health-concern", category: "health", label: "Ask about a health concern", enabled: true,
    prompt: "I have a health concern. Help me understand what information to gather and what questions to ask a doctor.",
  },
  {
    id: "improve-my-sleep", category: "health", label: "Improve my sleep", enabled: true,
    prompt: "What could be affecting my sleep and how can I improve it?",
  },
  {
    id: "prepare-for-a-doctor-visit", category: "health", label: "Prepare for a doctor visit", enabled: true,
    prompt: "How can I prepare for my next doctor's appointment?",
  },
  {
    id: "help-my-child-learn", category: "family", label: "Help my child learn", enabled: true,
    prompt: "My child is struggling with schoolwork. How can I help?",
  },
  {
    id: "choose-a-school", category: "family", label: "Choose a school", enabled: true,
    prompt: "What should I consider when choosing a school for my child?",
  },
  {
    id: "care-for-aging-parents", category: "family", label: "Care for aging parents", enabled: true,
    prompt: "How can I plan for the changing needs of my aging parents?",
  },
  {
    id: "understand-a-contract", category: "legal", label: "Understand a contract", enabled: true,
    prompt: "What questions should I ask before signing a contract?",
  },
  {
    id: "explore-visa-options", category: "legal", label: "Explore visa options", enabled: true,
    prompt: "How can I understand which visa options might fit my situation?",
  },
  {
    id: "start-a-business", category: "legal", label: "Start a business", enabled: true,
    prompt: "What should I consider before starting my own business?",
  },
  {
    id: "adopt-a-pet", category: "lifestyle", label: "Adopt a pet", enabled: true,
    prompt: "How can I decide whether my family is ready to adopt a dog?",
  },
  {
    id: "buy-a-car", category: "lifestyle", label: "Buy a car", enabled: true,
    prompt: "How should I decide between buying a new or used car?",
  },
  {
    id: "plan-a-vacation", category: "lifestyle", label: "Plan a vacation", enabled: true,
    prompt: "Help me plan a family vacation that fits our interests and budget.",
  },
  {
    id: "move-to-a-new-city", category: "lifestyle", label: "Move to a new city", enabled: true,
    prompt: "What should I consider before moving to a new city?",
  },
  {
    id: "find-the-right-person", category: "people", label: "Find the right person", enabled: true,
    prompt: "Help me figure out who would be the right person to talk to about a decision I'm facing.",
  },
  {
    id: "find-a-mentor", category: "people", label: "Find a mentor", enabled: true,
    prompt: "How can I find a mentor who has experience in my field?",
  },
  {
    id: "talk-to-a-tax-expert", category: "people", label: "Talk to a tax expert", enabled: true,
    prompt: "Help me find a tax expert who understands my situation.",
  },
  {
    id: "get-a-second-opinion", category: "people", label: "Get a second opinion", enabled: true,
    prompt: "How can I find someone qualified to give me a second opinion?",
  },
  {
    id: "learn-from-experience", category: "people", label: "Learn from experience", enabled: true,
    prompt: "Help me connect with someone who has faced a similar decision.",
  },
  {
    id: "find-a-career-coach", category: "people", label: "Find a career coach", enabled: true,
    prompt: "Help me find a career coach who can guide my next move.",
  },
  {
    id: "find-a-college-advisor", category: "people", label: "Find a college advisor", enabled: true,
    prompt: "Help me find someone experienced in college admissions.",
  },
  {
    id: "find-a-financial-advisor", category: "people", label: "Find a financial advisor", enabled: true,
    prompt: "Help me find a financial professional who can help me evaluate my options.",
  },
];
