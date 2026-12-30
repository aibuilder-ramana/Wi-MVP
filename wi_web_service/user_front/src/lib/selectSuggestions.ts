import type { PromptSuggestion } from "./promptSuggestions";

const count = 4;

// Recent IDs are newest first. Reserve a place for finding a person, then
// prefer fresh topics before reusing a category or a recently shown idea.
export function selectSuggestions(
  catalog: readonly PromptSuggestion[],
  recent: readonly string[],
  defaults: readonly string[],
): PromptSuggestion[] {
  const byId = new Map(catalog.filter((item) => item.enabled && item.id && item.label.trim() && item.prompt.trim())
    .map((item) => [item.id, item]));
  const pool = Array.from(byId.values());
  for (let i = pool.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [pool[i], pool[j]] = [pool[j], pool[i]];
  }
  // Preserve a shuffled order within each priority group.
  const priority = (item: PromptSuggestion) => {
    if (!recent.length) return defaults.includes(item.id) ? defaults.indexOf(item.id) : defaults.length;
    const age = recent.indexOf(item.id);
    return age < 0 ? 0 : recent.length - age;
  };
  pool.sort((a, b) => priority(a) - priority(b));
  const person = pool.find((item) => item.category === "people");
  const choices: PromptSuggestion[] = [];
  const categories = new Set(person ? [person.category] : []);
  const available = pool.filter((item) => item !== person);
  const limit = count - (person ? 1 : 0);
  const current = recent.slice(0, count);
  while (choices.length < limit && available.length) {
    // In a small library, prefer a fresh idea in a familiar category over
    // repeating one of the buttons currently on screen.
    const reuse = current.includes(available[0].id);
    const next = available.findIndex((item) => !categories.has(item.category) && (reuse || !current.includes(item.id)));
    const [item] = available.splice(Math.max(0, next), 1);
    choices.push(item);
    categories.add(item.category);
  }
  if (person) choices.push(person);
  return choices;
}
