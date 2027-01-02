// Builds the Round 2 deck: ../UdyamiSaathi_GHCI27_Round2.pptx
// Run: node build_deck.js   (needs assets/ from prep_assets.py)
const path = require("path");
const pptxgen = require("pptxgenjs");
const { applyTheme } = require(process.env.PPTX_SKILL + "/scripts/apply_theme.js");

const A = (f) => path.join(__dirname, "assets", f);
const OUT = path.join(__dirname, "..", "UdyamiSaathi_GHCI27_Round2.pptx");
const LIVE = "https://34-226-101-255.sslip.io";
const REPO = "github.com/Bharath268pro/udyamloop";

const THEME = {
  name: "UdyamiSaathi",
  headFontFace: "Calibri",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "1F1A33", lt1: "FFFFFF", dk2: "33237A", lt2: "F3EFFD",
    accent1: "6A4FC8", accent2: "F6C9DA", accent3: "CDEFD9", accent4: "FFE9A8",
    accent5: "FBD7C2", accent6: "D5E3FB", hlink: "6A4FC8", folHlink: "8A6FD8",
  },
};

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5
pres.title = "UdyamiSaathi: GHCI 27 Round 2";
pres.author = "Team UdyamLoop";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor;
const W = 13.333;

// ---- layouts ---------------------------------------------------------------------------
pres.defineSlideMaster({
  title: "DARK",
  background: { color: C.text2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.7, y: 1.6, w: 7.4, h: 1.6, fontSize: 54, bold: true, color: C.background1, valign: "bottom", align: "left", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.7, y: 3.35, w: 7.2, h: 1.6, fontSize: 22, color: C.background2, valign: "top", margin: 0 }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: C.background1 },
  margin: [0.5, 0.6, 0.6, 0.6],
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.4, w: 12.1, h: 0.9, fontSize: 34, bold: true, color: C.text2, valign: "middle", margin: 0 }, text: "" } },
    { text: { text: "UdyamiSaathi · GHCI 27 · Problem Statement 1", options: { x: 0.6, y: 7.0, w: 6, h: 0.3, fontSize: 10, color: "7A7391", margin: 0 } } },
  ],
  slideNumber: { x: 12.3, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: "7A7391", align: "right" },
});

// ---- helpers ---------------------------------------------------------------------------
const PHONE_RATIO = 824 / 1830;
function phone(slide, file, x, y, h, caption) {
  const w = h * PHONE_RATIO;
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, {
    x: x - 0.06, y: y - 0.06, w: w + 0.12, h: h + 0.12, rectRadius: 0.22,
    fill: { color: C.background1 }, line: { color: "D9D1F3", width: 1 },
    shadow: { type: "outer", color: "33237A", opacity: 0.18, blur: 8, offset: 3, angle: 90 },
    objectName: "phone frame " + file,
  });
  slide.addImage({ path: A(file), x, y, w, h, altText: "App screen: " + (caption || file), objectName: "screen " + file });
  if (caption) {
    slide.addText(caption, { x: x - 0.25, y: y + h + 0.12, w: w + 0.5, h: 0.4, fontSize: 12, color: "5A5470", align: "center", isTextBox: true, margin: 0, objectName: "caption " + file });
  }
  return w;
}
function card(slide, x, y, w, h, color, head, body, opts = {}) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.15, fill: { color }, line: { type: "none" }, objectName: "card " + head });
  slide.addText(head, { x: x + 0.25, y: y + 0.18, w: w - 0.5, h: 0.45, fontSize: opts.headSize || 18, bold: true, color: C.text2, isTextBox: true, margin: 0, valign: "top" });
  const items = Array.isArray(body) ? body : [body];
  slide.addText(items.map((t, i) => ({ text: t, options: { bullet: items.length > 1 ? { indent: 14 } : false, breakLine: i < items.length - 1, paraSpaceAfter: 4 } })),
    { x: x + 0.25, y: y + 0.68, w: w - 0.5, h: h - 0.85, fontSize: opts.size || 14, color: C.text1, isTextBox: true, margin: 0, valign: "top" });
}
function num(slide, x, y, n, color) {
  slide.addShape(pres.shapes.OVAL, { x, y, w: 0.5, h: 0.5, fill: { color: color || C.accent1 }, line: { type: "none" } });
  slide.addText(String(n), { x, y, w: 0.5, h: 0.5, fontSize: 16, bold: true, color: C.background1, align: "center", valign: "middle", isTextBox: true, margin: 0 });
}
const content = (section, title) => {
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: section });
  s.addText(title, { placeholder: "title" });
  return s;
};

// ---- 1. Title --------------------------------------------------------------------------
pres.addSection({ title: "Opening" });
let s = pres.addSlide({ masterName: "DARK", sectionTitle: "Opening" });
s.addText("UdyamiSaathi", { placeholder: "title" });
s.addText("A learning companion that helps women turn a skill or a product into a business, in Hindi and English", { placeholder: "body" });
s.addText([
  { text: "GHCI 27 Hackathon · Round 2 prototype", options: { breakLine: true } },
  { text: "Problem Statement 1: Founder's Edge, GenAI for Equitable Entrepreneurship", options: { breakLine: true } },
  { text: "Team UdyamLoop" },
], { x: 0.7, y: 5.3, w: 7.4, h: 1.2, fontSize: 16, color: C.accent2, isTextBox: true, margin: 0, valign: "top" });
s.addImage({ path: A("illustration.png"), x: 8.55, y: 1.55, w: 4.1, h: 4.1 * 583 / 768, altText: "Illustration of a woman at her stall", objectName: "illustration" });
s.addNotes("Introduce the team and the one-line idea: UdyamiSaathi helps women with a skill or a small business learn the business side with their own product and prices, in Hindi or English, and make one better decision each day.");

// ---- 2. Problem ------------------------------------------------------------------------
pres.addSection({ title: "Problem and solution" });
s = content("Problem and solution", "Women with a skill rarely get to learn the business side");
s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 0.6, y: 1.6, w: 3.7, h: 2.35, rectRadius: 0.15, fill: { color: C.accent2 }, line: { type: "none" } });
s.addText("35%", { x: 0.85, y: 1.75, w: 3.2, h: 1.0, fontSize: 60, bold: true, color: C.text2, isTextBox: true, margin: 0 });
s.addText("credit gap for women-owned MSMEs, against 24% for all MSMEs", { x: 0.85, y: 2.8, w: 3.25, h: 1.0, fontSize: 15, color: C.text1, isTextBox: true, margin: 0, valign: "top" });
s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: 4.55, y: 1.6, w: 3.7, h: 2.35, rectRadius: 0.15, fill: { color: C.accent6 }, line: { type: "none" } });
s.addText("9 of 10", { x: 4.8, y: 1.75, w: 3.2, h: 1.0, fontSize: 60, bold: true, color: C.text2, isTextBox: true, margin: 0 });
s.addText("study countries, India among them, where women micro-entrepreneurs use a mobile for business less than men", { x: 4.8, y: 2.8, w: 3.25, h: 1.05, fontSize: 15, color: C.text1, isTextBox: true, margin: 0, valign: "top" });
s.addText([
  { text: "Who we build for", options: { bold: true, fontSize: 20, color: C.text2, breakLine: true } },
  { text: "Women who make, grow, cook, stitch or sell, or only have an idea", options: { bullet: true, breakLine: true } },
  { text: "Little formal business training; often a basic or shared phone", options: { bullet: true, breakLine: true } },
  { text: "Most comfortable in Hindi, or a mix of Hindi and English", options: { bullet: true, breakLine: true } },
  { text: "Cannot afford a costly mistake while learning", options: { bullet: true } },
], { x: 8.6, y: 1.6, w: 4.2, h: 3.6, fontSize: 16, color: C.text1, isTextBox: true, margin: 0, valign: "top", paraSpaceAfter: 8 });
s.addText("Existing help is mostly forms, schemes and chat. What is missing is a safe place to practise the money decisions with her own numbers.", { x: 0.6, y: 4.35, w: 7.65, h: 1.0, fontSize: 17, italic: true, color: C.text2, isTextBox: true, margin: 0 });
s.addText("Sources: SIDBI, Understanding the Indian MSME sector, May 2025 (survey of 2,097 MSMEs); GSMA Mobile for Development, women micro-entrepreneurs study. We have not yet interviewed owners ourselves.", { x: 0.6, y: 6.2, w: 12.1, h: 0.6, fontSize: 11, color: "6B6585", isTextBox: true, margin: 0 });
s.addNotes("Evidence is from official and industry reports, read by us. We are honest that we have no first-hand interviews yet.");

// ---- 3. The loop -----------------------------------------------------------------------
s = content("Problem and solution", "One loop: learn, decide, then see what happened");
const steps = [
  ["Assess", "Placement test sets her level", C.accent2], ["Understand", "Her product, price, cost and dream", C.accent6],
  ["Recommend", "A course of 14 modules in 3 levels", C.accent4], ["Teach", "Lessons and tests with her own figures", C.accent3],
  ["Act", "One costed plan for tomorrow", C.accent5], ["Measure", "Days after the plan, against days before", C.accent2],
  ["Adapt", "Skill record and next module update", C.accent6],
];
steps.forEach(([h, b, col], i) => {
  const x = 0.6 + i * 1.78;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: 1.9, w: 1.62, h: 2.5, rectRadius: 0.15, fill: { color: col }, line: { type: "none" }, objectName: "step " + h });
  num(s, x + 0.56, 2.08, i + 1, C.accent1);
  s.addText(h, { x: x + 0.08, y: 2.7, w: 1.46, h: 0.45, fontSize: 17, bold: true, color: C.text2, align: "center", isTextBox: true, margin: 0 });
  s.addText(b, { x: x + 0.12, y: 3.15, w: 1.38, h: 1.15, fontSize: 13, color: C.text1, align: "center", isTextBox: true, margin: 0, valign: "top" });
});
s.addText([
  { text: "The rule that holds it together: ", options: { bold: true } },
  { text: "GenAI listens, explains and teaches. Ordinary code calculates every amount, and a number checker stops any generated figure that code did not calculate. She accepts, changes or rejects every plan." },
], { x: 0.6, y: 4.9, w: 12.1, h: 1.0, fontSize: 17, color: C.text1, isTextBox: true, margin: 0 });
s.addNotes("This is the ASSESS, UNDERSTAND, RECOMMEND, TEACH, ACT, MEASURE, ADAPT loop from our Round 1 idea, now built.");

// ---- 4. Placement and course -----------------------------------------------------------
pres.addSection({ title: "Key features" });
s = content("Key features", "A placement test, then a course built around her own product");
phone(s, "phone-placement.png", 0.9, 1.5, 4.9, "Placement: stage, business and 6 money questions");
phone(s, "phone-level.png", 3.75, 1.5, 4.9, "Her level and recommended course");
phone(s, "phone-lesson.png", 6.6, 1.5, 4.9, "Lesson with her product as the example");
card(s, 9.55, 1.5, 3.2, 4.9, C.background2, "What she gets", [
  "3 levels, 14 modules, food and textile businesses first",
  "Each module: outcomes, five sections, a worksheet with her figures, key terms and a task",
  "Read aloud on the phone, no typing needed to learn",
  "Teaching text is the same for all; examples use her product, prices and dream",
], { size: 14 });
s.addNotes("Demo owner is invented: Sunita, a tea stall. The course placed her at Level 2 and every example uses Masala chai at the price and cost she gave.");

// ---- 5. Tests --------------------------------------------------------------------------
s = content("Key features", "Tests that teach, with every answer calculated by code");
phone(s, "phone-test-result.png", 0.9, 1.5, 4.9, "A try with wrong answers explained");
phone(s, "phone-test-pass.png", 3.75, 1.5, 4.9, "Pass, and the next module opens");
card(s, 6.75, 1.5, 6.0, 2.3, C.accent3, "How a test works", [
  "6 questions about her own business; 5 right to pass",
  "Code works out every right answer and every wrong option",
  "Wrong answers come with the reason, and the parts to read again",
  "A new try shows the options in a new order",
]);
card(s, 6.75, 4.05, 6.0, 2.35, C.accent4, "Skills she can see and correct", [
  "Each skill shows the evidence: not yet shown, practising, or shown",
  "If it looks wrong she changes it; her word counts",
  "No personality, intelligence or learning-style labels",
]);
s.addNotes("Numbers in questions, for example 12 times 8 rupees is 96 rupees, come from code, never from the model.");

// ---- 6. Daily decision -----------------------------------------------------------------
s = content("Key features", "Every day: one costed decision for tomorrow");
phone(s, "phone-readback.png", 0.9, 1.5, 4.9, "Her entry read back before saving");
phone(s, "phone-today.png", 3.75, 1.5, 4.9, "Tomorrow's plan with its cost");
phone(s, "phone-accepted.png", 6.6, 1.5, 4.9, "She decides: yes, change, later or no");
card(s, 9.55, 1.5, 3.2, 4.9, C.accent5, "How it decides", [
  "Demand range from comparable past days",
  "Refuses to advise with under 7 days of records",
  "Counts days an item ran out",
  "Shows money lost to leftovers and to missed sales",
  "Later, compares days after the plan with days before",
], { size: 14 });
s.addNotes("This part still uses the invented sample tea stall history and fixed English wording. The day entry reader is a rule-based stand-in, not GenAI.");

// ---- 7. Beyond the course --------------------------------------------------------------
s = content("Key features", "Beyond the course: market, simulator and Academy");
phone(s, "phone-library.png", 0.9, 1.5, 4.9, "Library and today's market, dated");
phone(s, "phone-simulator.png", 3.75, 1.5, 4.9, "Price, cost and sales simulator");
phone(s, "phone-academy-sim.png", 6.6, 1.5, 4.9, "Academy simulation, Module 1");
card(s, 9.55, 1.5, 3.2, 4.9, C.accent6, "Also in the prototype", [
  "31 free videos, courses and papers matched to modules",
  "Wholesale prices and the dollar rate, always with their date",
  "Dashboard, streaks, calendar, progress and certificates",
  "Academy: 15 modules planned; Module 1 complete with cases, tasks and a 3-level simulation",
], { size: 14 });

// ---- 8. Languages ----------------------------------------------------------------------
s = content("Key features", "Hindi and English, chosen so the team can check every word");
phone(s, "phone-welcome-hi.png", 0.9, 1.5, 4.9, "Welcome page in Hindi");
phone(s, "phone-dashboard-hi.png", 3.75, 1.5, 4.9, "Dashboard in Hindi");
phone(s, "phone-lesson-hi.png", 6.6, 1.5, 4.9, "Lesson in Hindi, read aloud");
card(s, 9.55, 1.5, 3.2, 2.6, C.accent2, "A change from Round 1", "Our idea promised Tamil. We switched to Hindi and English because our team can review them; Tamil comes back when a reviewer joins.", { size: 14 });
card(s, 9.55, 4.35, 3.2, 2.05, C.background2, "Still to do", "Hindi text is AI-drafted and awaits review by a Hindi speaker. The daily plan card is English only for now.", { size: 14 });

// ---- 9. Architecture -------------------------------------------------------------------
pres.addSection({ title: "Technical approach" });
s = content("Technical approach", "Technology stack and system architecture");
const box = (x, y, w, h, t, col, sub) => {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.12, fill: { color: col }, line: { color: "B9ACE8", width: 1 }, objectName: "box " + t });
  s.addText([{ text: t, options: { bold: true, breakLine: !!sub } }].concat(sub ? [{ text: sub, options: { fontSize: 11 } }] : []),
    { x: x + 0.1, y, w: w - 0.2, h, fontSize: 14, color: C.text1, align: "center", valign: "middle", isTextBox: true, margin: 0 });
};
// a negative width or height corrupts the file: draw from the top-left corner and flip instead
const arrow = (x1, y1, x2, y2) => s.addShape(pres.shapes.LINE, {
  x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1),
  flipH: x2 < x1, flipV: y2 < y1, line: { color: C.accent1, width: 2, endArrowType: "triangle" } });
box(0.6, 1.55, 2.2, 1.0, "Owner's phone", C.accent2, "mobile web pages");
box(0.6, 3.1, 2.2, 1.0, "HTTPS (Caddy)", C.background2, "AWS Lightsail server");
arrow(1.7, 2.55, 1.7, 3.1);
box(3.4, 1.55, 2.6, 1.0, "FastAPI app", C.accent6, "pages, sign-in, invite code");
arrow(2.8, 3.6, 3.4, 2.3);
box(3.4, 2.9, 2.6, 0.8, "Placement and skills", C.accent3);
box(3.4, 3.85, 2.6, 0.8, "Course personalisation", C.accent3);
box(3.4, 4.8, 2.6, 0.8, "Day entry and read-back", C.accent3);
box(6.6, 2.9, 2.6, 0.8, "Calculation", C.accent4, "margins, leftovers, answers");
box(6.6, 3.85, 2.6, 0.8, "Demand range and rules", C.accent4);
box(6.6, 4.8, 2.6, 0.8, "Outcome check", C.accent4);
box(6.6, 1.55, 2.6, 1.0, "Writer (GenAI)", C.accent5, "Claude, optional, swappable");
box(9.8, 1.55, 2.9, 1.0, "Number checker", C.accent2, "blocks figures code did not make");
arrow(9.2, 2.05, 9.8, 2.05);
arrow(4.7, 2.55, 4.7, 2.9);
arrow(6.0, 3.3, 6.6, 3.3);
arrow(7.9, 2.9, 7.9, 2.55);
box(9.8, 3.35, 2.9, 1.5, "SQLite records", C.background2, "owners, business, days, tests, skills, choices, every model call");
arrow(9.2, 4.1, 9.8, 4.1);
s.addText([
  { text: "Stack: ", options: { bold: true } },
  { text: "Python 3.12 · FastAPI · Jinja2 server-rendered pages · SQLModel and SQLite · pytest (449 tests) · Docker · Caddy · AWS Lightsail · browser speech for read-aloud" },
], { x: 0.6, y: 5.95, w: 12.1, h: 0.7, fontSize: 14, color: C.text1, isTextBox: true, margin: 0 });
s.addNotes("Modules stay separate: capture, records, calculation, forecasting, recommendation and explanation. Pages are server-rendered so they work on a basic phone browser.");

// ---- 10. GenAI -------------------------------------------------------------------------
s = content("Technical approach", "GenAI models and components, with their honest status");
const hdr = (t) => ({ text: t, options: { bold: true, color: C.background1, fill: { color: C.accent1 } } });
const rows = [
  [hdr("Component"), hdr("Model or method"), hdr("Status today")],
  ["Lesson examples rewritten around her vision, in her language", "Claude Opus 5.5 (claude-opus-5-5), behind one swappable model interface; effort low; server fallbacks on", "Built; tested with a stand-in client; not yet run against the live API"],
  ["Number checker on every generated text", "Code: every number must match a calculated value, else the fixed wording is shown", "Implemented and tested"],
  ["Course, tests and Hindi drafts (14 modules)", "Drafted with GenAI help during the build", "Drafted; awaiting team and Hindi review"],
  ["Reading a typed day entry", "Rule-based stand-in (not GenAI); LLM extraction with a fixed schema is next", "Implemented with the stand-in"],
  ["Read aloud", "The phone browser's own speech; nothing sent to a server", "Implemented"],
  ["Model call log and cache", "Input, settings, output and check result stored; repeats served from the log", "Implemented and tested"],
];
s.addTable(rows, { x: 0.6, y: 1.55, w: 12.1, colW: [3.6, 5.0, 3.5], fontSize: 13, color: C.text1, border: { type: "solid", color: "D9D1F3", pt: 1 }, fill: { color: C.background1 }, valign: "middle", rowH: 0.62 });
s.addText("Why this split: a language model can explain warmly in Hindi, but it must never invent a price, a margin or an amount of money.", { x: 0.6, y: 6.15, w: 12.1, h: 0.6, fontSize: 15, italic: true, color: C.text2, isTextBox: true, margin: 0 });
s.addNotes("We are explicit that the hosted model has not yet been run against the live API in this prototype.");

// ---- 11. Data --------------------------------------------------------------------------
s = content("Technical approach", "Data sources and how they are processed");
const drows = [
  [hdr("Source"), hdr("What we use it for"), hdr("How it is handled")],
  ["Her own entries and answers", "Placement, course examples, tests, daily plan", "Read back before saving; corrections keep the old figures"],
  ["Course content files", "14 modules, tests, Academy Module 1", "Plain data, so a new sector or language needs no code change"],
  ["Agmarknet public view", "Wholesale prices of her materials", "Shown with the market date; never estimated (not a documented service)"],
  ["European Central Bank via frankfurter.dev", "Dollar rate for export lessons", "Shown with its date"],
  ["31 free resources", "Business Library", "Links checked 31 Dec 2026"],
  ["Sample tea stall", "Demo history", "Invented and labelled on every page"],
];
s.addTable(drows, { x: 0.6, y: 1.55, w: 12.1, colW: [3.4, 4.0, 4.7], fontSize: 13, color: C.text1, border: { type: "solid", color: "D9D1F3", pt: 1 }, fill: { color: C.background1 }, valign: "middle", rowH: 0.58 });
s.addText("Missing price or cost? The lesson uses a typical figure for that kind of business and says so. With too little history, the plan says so instead of guessing.", { x: 0.6, y: 5.9, w: 12.1, h: 0.7, fontSize: 15, color: C.text2, isTextBox: true, margin: 0 });

// ---- 12. Security, privacy, responsible AI ---------------------------------------------
pres.addSection({ title: "Trust and scale" });
s = content("Trust and scale", "Security, privacy and responsible AI");
card(s, 0.6, 1.55, 3.9, 4.9, C.accent6, "Security", [
  "Passwords hashed with scrypt",
  "Only a hash of each sign-in token is stored; HttpOnly cookies over HTTPS",
  "Each owner sees only her own business",
  "Invite code on the shared demo",
  "No keys or real data in the repository",
], { size: 16 });
card(s, 4.72, 1.55, 3.9, 4.9, C.accent3, "Privacy", [
  "Consent at sign-up; minimum data, no Aadhaar or bank details",
  "Download all her data in one file",
  "Delete her account and every record, with password and a tick",
  "The page says what leaves the phone when a hosted model is used",
], { size: 16 });
card(s, 8.84, 1.55, 3.9, 4.9, C.accent2, "Responsible AI", [
  "Code calculates every amount; a checker blocks the rest",
  "She accepts, changes or rejects every plan",
  "No price cut, spending or borrowing advice without its effect on margin and cash",
  "No ability labels; her skill record can be corrected",
  "Invented data is always labelled",
], { size: 16 });

// ---- 13. Scale and next ----------------------------------------------------------------
s = content("Trust and scale", "Scalability, real-world use, and what is still to prove");
card(s, 0.6, 1.55, 5.9, 2.65, C.accent4, "Built to widen", [
  "New sectors and languages are data files; tests render every module for every kind of business",
  "One model interface: swap Claude for an open model without touching lessons",
  "Runs today on one small server at about $7 a month; moves to containers as usage grows",
], { size: 16 });
card(s, 0.6, 4.4, 5.9, 2.05, C.accent3, "Real-world path", [
  "Work through self-help groups and women field agents, who already reach these owners",
  "A helper can sit with her: large buttons, read-aloud, no typing needed to learn",
], { size: 16 });
card(s, 6.75, 1.55, 6.0, 4.9, C.background2, "Not yet done, and next", [
  "A supervised trial with real owners, with consent, measuring harm as well as benefit",
  "Run the hosted model live and measure its cost per lesson",
  "Hindi review by a native speaker; then Tamil",
  "Speech entry for the day's sales",
  "Test on a low-cost phone and with a screen reader",
], { size: 18 });

// ---- 14. Others in this space ----------------------------------------------------------
s = content("Trust and scale", "Others in this space, and where we differ");
const orows = [
  [hdr("Product"), hdr("What it offers"), hdr("How we differ")],
  ["Udyam Saathi (MNR Technologies)", "Registrations, GST, schemes and bookkeeping by voice in 10 languages", "We teach the business with her own numbers, and test it"],
  ["Business AI on WhatsApp (Meta)", "Customer chat, product suggestions, bookings", "We do not replace customer chat; we help her decide"],
  ["Haqdarshak; myScheme", "Finding government schemes", "We link to them rather than rebuild them"],
];
s.addTable(orows, { x: 0.6, y: 1.55, w: 12.1, colW: [3.4, 4.5, 4.2], fontSize: 16, color: C.text1, border: { type: "solid", color: "D9D1F3", pt: 1 }, fill: { color: C.background1 }, valign: "middle", rowH: 0.85 });
s.addText("We are not the first business helper for small owners. Our bet is narrower: practise the money decisions safely, with figures that code has checked, in her language.", { x: 0.6, y: 5.6, w: 12.1, h: 0.8, fontSize: 18, italic: true, color: C.text2, isTextBox: true, margin: 0 });
s.addText("Competitor features are from their own pages, read in December 2026; we have not used these products.", { x: 0.6, y: 6.5, w: 12.1, h: 0.4, fontSize: 11, color: "6B6585", isTextBox: true, margin: 0 });

// ---- 15. Close -------------------------------------------------------------------------
pres.addSection({ title: "Close" });
s = pres.addSlide({ masterName: "DARK", sectionTitle: "Close" });
s.addText("Try UdyamiSaathi", { placeholder: "title" });
s.addText([
  { text: "Live prototype: " + LIVE, options: { breakLine: true, hyperlink: { url: LIVE } } },
  { text: "Code: " + REPO, options: { breakLine: true } },
  { text: "Sign-up needs the invite code in our submission notes" },
], { placeholder: "body" });
s.addText("All people, businesses and figures in this demo are invented.", { x: 0.7, y: 5.6, w: 7.4, h: 0.5, fontSize: 14, color: C.accent2, isTextBox: true, margin: 0 });
s.addImage({ path: A("illustration.png"), x: 8.55, y: 1.55, w: 4.1, h: 4.1 * 583 / 768, altText: "Illustration of a woman at her stall", objectName: "illustration close" });

(async () => {
  await pres.writeFile({ fileName: OUT });
  await applyTheme(OUT, THEME);
  console.log("wrote", OUT);
})();
