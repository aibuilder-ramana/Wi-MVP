// The experts on the visitor's landing: dummy profiles showing how the page will look once
// real experts fill it (owner, 2026-12-31). Not connected to the backend.
import amira from "@/assets/landing/expert-amira.jpg";
import daniel from "@/assets/landing/daniel.jpg";
import helen from "@/assets/landing/expert-helen.jpg";
import julian from "@/assets/landing/expert-julian.jpg";
import marcus from "@/assets/landing/expert-marcus.jpg";
import priya from "@/assets/landing/expert-priya.jpg";
import rachel from "@/assets/landing/expert-rachel.jpg";
import sophie from "@/assets/landing/sophie.jpg";

export type LandingExpert = {
  name: string; area: string; years: number; photo: string; quote: string; about: string;
  /** What lands in the message box from "Talk to …" (the visitor edits or sends it). */
  opener: string;
};

export const landingExperts: LandingExpert[] = [
  { name: "Sophie Martin", area: "Career development", years: 16, photo: sophie.src,
    quote: "Want a change without starting over? Let’s find what you keep.",
    about: "Sophie works with people at a turning point: a new field, going independent, or a role that no longer fits.",
    opener: "I’m thinking about a change in my work. " },
  { name: "Daniel Brooks", area: "Architecture", years: 22, photo: daniel.src,
    quote: "Renovating? Let’s catch the expensive mistakes while they’re still on paper.",
    about: "Daniel designs and reshapes homes, and helps people decide what is worth changing before any wall comes down.",
    opener: "I’m planning a renovation. " },
  { name: "Marcus Bell", area: "Chef and restaurant owner", years: 18, photo: marcus.src,
    quote: "Great food, thin margins? Show me your menu.",
    about: "Marcus has opened and run kitchens, and works with owners on menus, costs and teams.",
    opener: "I need help with my restaurant. " },
  { name: "Amira Haddad", area: "Software and product", years: 12, photo: amira.src,
    quote: "Shipping a lot that doesn’t matter? Let’s agree on the problem first.",
    about: "Amira leads product teams and helps them decide what to build, and what to leave out.",
    opener: "I’m rethinking what we’re building. " },
  { name: "Priya Raman", area: "Civil engineering", years: 14, photo: priya.src,
    quote: "Not sure your builder is right? Bring me the drawings and a photo.",
    about: "Priya works on site and reviews structures, damp, cracks and building plans with owners.",
    opener: "I’m unsure about some building work. " },
  { name: "Rachel Williams", area: "Business strategy", years: 20, photo: rachel.src,
    quote: "An idea isn’t a business yet. Let’s find out if yours can be.",
    about: "Rachel helps founders test an idea, price it and decide what to do first.",
    opener: "I have a business idea I want to test. " },
  { name: "Julián Quispe", area: "Agriculture", years: 30, photo: julian.src,
    quote: "Plants failing? Let’s look at your soil and water before we blame the seed.",
    about: "Julián has farmed all his life and teaches growers to read what their land is telling them.",
    opener: "My plants are failing. " },
  { name: "Helen Carter", area: "Education", years: 25, photo: helen.src,
    quote: "Thinking of studying again? Start with the life you want, then pick the course.",
    about: "Helen guides adults and students through what to study, where, and whether now is the time.",
    opener: "I’m weighing what to study next. " },
];
