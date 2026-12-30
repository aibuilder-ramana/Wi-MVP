// From user_front, run node --experimental-strip-types --test tests/visitorSuggestions.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { firstIdeas, promptSuggestions } from "../src/lib/promptSuggestions.ts";
import { selectSuggestions } from "../src/lib/selectSuggestions.ts";

const ids = (ideas) => ideas.map((idea) => idea.id);
const select = (catalog, recent = []) => selectSuggestions(catalog, recent, firstIdeas);

test("the first visit uses the four approved prompts in order", () => {
  const ideas = select(promptSuggestions);
  assert.deepEqual(ideas.map((idea) => idea.label), [
    "Compare colleges", "Switch careers", "Plan for taxes", "Find the right person",
  ]);
  assert.ok(promptSuggestions.filter((idea) => idea.enabled).length >= 30);
  assert.equal(new Set(ids(promptSuggestions)).size, promptSuggestions.length);
  assert.ok(promptSuggestions.every((idea) => idea.prompt.trim() && idea.label.trim()));
});

test("refresh keeps one people prompt, four topics, and skips the last three sets", () => {
  let recent = [];
  for (let i = 0; i < 100; i++) {
    const ideas = select(promptSuggestions, recent);
    assert.equal(ideas.length, 4);
    assert.equal(new Set(ideas.map((idea) => idea.category)).size, 4);
    assert.equal(ideas.filter((idea) => idea.category === "people").length, 1);
    assert.ok(ideas.every((idea) => !recent.includes(idea.id)));
    recent = [...ids(ideas), ...recent].slice(0, 12);
  }
});

test("empty, disabled, incomplete and duplicate scenarios don't create unusable buttons", () => {
  const [a, b, c] = promptSuggestions;
  assert.deepEqual(select([]), []);
  assert.deepEqual(select([a, a, { ...b, enabled: false }, { ...c, prompt: "  " }]), [a]);
  const withoutPeople = promptSuggestions.filter((idea) => idea.category !== "people");
  assert.equal(select(withoutPeople).length, 4);
  const partial = select(promptSuggestions.map((item) => ({ ...item, enabled: !firstIdeas.includes(item.id) })));
  assert.equal(partial.length, 4);
  assert.equal(partial.filter((item) => item.category === "people").length, 1);
});

test("a small catalog can refresh even when all the fresh ideas share one topic", () => {
  const previous = select(promptSuggestions);
  const extras = promptSuggestions.filter((idea) => idea.category === "health");
  const next = select([...previous, ...extras], ids(previous));
  assert.equal(next.length, 4);
  assert.ok(extras.every((idea) => next.includes(idea)));
  assert.equal(next.at(-1).category, "people");
});

test("hundreds of scenarios work without mutating the catalog", () => {
  const catalog = Object.freeze(Array.from({ length: 500 }, (_, i) => ({
    ...promptSuggestions[i % promptSuggestions.length], id: String(i),
  })));
  const ideas = select(catalog);
  assert.equal(new Set(ids(ideas)).size, 4);
  assert.equal(new Set(ideas.map((idea) => idea.category)).size, 4);
  assert.equal(ideas.filter((idea) => idea.category === "people").length, 1);
});
