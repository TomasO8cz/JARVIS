// Set these in web/.env.local (see Vite env files) instead of editing this file, e.g.
//   VITE_HUGGINGGPT_BASE_URL=http://192.168.1.10:8004
//   VITE_CHAT_GPT_URL=http://localhost:11434
//   VITE_CHAT_GPT_LLM=llama3.1:8b
//   VITE_LANGUAGE=cs   (cs = čeština, default; en = English)
//   VITE_ASSISTANT_NAME=Jarvis   (keep equal to assistant_name in the server config)
const HUGGINGGPT_BASE_URL = import.meta.env.VITE_HUGGINGGPT_BASE_URL || "http://localhost:8004"

// Direct chat mode (double click on the setting icon) talks to an OpenAI-compatible
// /v1/chat/completions endpoint. The default is a local Ollama server, so no cloud API is called.
const CHAT_GPT_URL = import.meta.env.VITE_CHAT_GPT_URL || "http://localhost:11434"
const CHAT_GPT_LLM = import.meta.env.VITE_CHAT_GPT_LLM || "llama3.1:8b"
// A local server needs no API key; only api.openai.com does.
const CHAT_GPT_NEEDS_KEY = CHAT_GPT_URL.includes("api.openai.com")

const ASSISTANT_NAME: string = import.meta.env.VITE_ASSISTANT_NAME || "Jarvis"
const LANGUAGE: "cs" | "en" = import.meta.env.VITE_LANGUAGE === "en" ? "en" : "cs"

// Texts of the web client in each language.
const TEXTS = {
  cs: {
    inputPlaceholder: "Napiš zprávu",
    illegalKey: "Neplatný API klíč",
    greeting: `Ahoj, jsem ${ASSISTANT_NAME}. Plánuje mě Claude, pomáhá mi lokální model a k dispozici mám desítky modelů na text, obrázky a zvuk. Co pro tebe můžu udělat?`,
    chatGreeting: "Ahoj, jsem tvůj lokální asistent. S čím ti můžu pomoct?",
  },
  en: {
    inputPlaceholder: "Input your message",
    illegalKey: "Illegal API Key",
    greeting: `Hi, I am ${ASSISTANT_NAME}. Claude plans my work, a local model helps me, and I have dozens of models for text, images and audio. What can I do for you?`,
    chatGreeting: "Hi, I am your local assistant. How can I help you?",
  },
}[LANGUAGE]

export {HUGGINGGPT_BASE_URL, CHAT_GPT_URL, CHAT_GPT_LLM, CHAT_GPT_NEEDS_KEY, LANGUAGE, TEXTS, ASSISTANT_NAME}
