// One dialog for the two static web apps, legacy pages and one-time links.
// The native modal owns focus and Escape. Shadow DOM keeps either app's
// reset, button styles and stacking contexts from changing the controls.
const routes = new Map([
  ["/connect/google", "user"],
  ["/api/connectors/google/connect", "user"],
  ["/auth/expert-google", "expert"],
  ["/experts/calendar/google/connect", "booking"],
]);

// Lucide icons (ISC), the set the rest of Wi uses; multi-part icons joined into one path.
const paths = {
  back: "m12 19-7-7 7-7M19 12H5",
  close: "M18 6 6 18M6 6l12 12",
  next: "m9 18 6-6-6-6",
  check: "M20 6 9 17l-5-5",
  play: "M6 3l14 9-14 9z",
  pause: "M6 4h4v16H6zM14 4h4v16h-4z",
  lock: "M5 11h14a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2zM7 11V7a5 5 0 0 1 10 0v4",
  shield: "M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1zM9 12l2 2 4-4",
  unlink: "m18.84 12.25 1.72-1.71h-.02a5 5 0 0 0-.12-7.07 5 5 0 0 0-6.95 0l-1.72 1.71M5.17 11.75l-1.71 1.71a5 5 0 0 0 .12 7.07 5 5 0 0 0 6.95 0l1.71-1.71M8 2v3M2 8h3M16 19v3M19 16h3",
  user: "M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
  file: "M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7zM14 2v4a2 2 0 0 0 2 2h4M10 9H8M16 13H8M16 17H8",
  trash: "M3 6h18M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2M10 11v6M14 11v6",
};
const icon = (name, size = 20) =>
  `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
const logos = {
  wi: "wi-logo.png",
  google: "brands/google.svg",
  gmail: "google-connect/gmail.png",
  calendar: "google-connect/calendar.png",
  tac: "google-connect/tac.jpg",
};
const logo = (key, size, alt = "") =>
  `<img width="${size}" height="${size}" src="/static/${logos[key]}" alt="${alt}">`;
const button = (id, label, style = "primary") =>
  `<button type="button" id="${id}" class="${style}">${label}</button>`;

function header(step) {
  const progress = [1, 2, 3].map((n) => `<i class="${n === step ? "here" : ""}"></i>`).join("");
  return `<div class="top">
      ${step === 1 ? "<span></span>" : '<button id="back" aria-label="Back">' + icon("back") + "</button>"}
      <button id="close" aria-label="Close">${icon("close")}</button>
    </div>
    <div class="rail" ${step ? 'role="img" aria-label="Step ' + step + ' of 3"' : 'aria-hidden="true"'}>${progress}</div>`;
}

function service(id, title, description, checked, required = false) {
  const tag = required ? "div" : "button";
  const toggle = required
    ? ""
    : `id="${id}" role="switch" aria-checked="${checked}" aria-label="${title}" aria-describedby="${id}-help"`;
  return `<${tag} class="service" ${toggle}>${logo(id, 35)}
    <span class="name"><b>${title}</b><span id="${id}-help">${description}</span></span>
    ${required ? '<span class="required">Required</span>' : '<span class="switch"><i></i></span>'}
  </${tag}>`;
}

function choose({ gmail, calendar, expert, calendarOnly }) {
  return `${header(1)}
    <div class="identity">
      <div class="apptile">${logo("wi", 40, "Wi")}</div><div class="bridge">${icon("shield", 16)}</div>
      <div class="apptile">${logo("google", 38, "Google")}</div>
    </div>
    <h1>${calendarOnly ? "Connect Google Calendar" : "Connect Google to Wi"}</h1>
    <p class="lead">${calendarOnly ? "Keep your consultations in sync with your schedule." : expert ? "Use Calendar for bookings and add Gmail if you’d like help with email." : "Choose which apps Wi can use to help you."}</p>
    <div class="services">
      ${calendarOnly ? "" : service("gmail", "Gmail", "Find emails and send replies you approve.", gmail)}
      ${service("calendar", "Google Calendar", expert ? "Check when you’re free and add confirmed bookings." : "View your schedule and manage events.", calendar, expert)}
    </div>
    <div id="hint" class="hint" aria-live="polite"></div>
    ${button("next", "Continue")}`;
}

function row(symbol, title, description) {
  return `<div class="privacyRow">${symbol === "google" ? logo("google", 21) : icon(symbol, 21)}
    <div><b>${title}</b><p>${description}</p></div></div>`;
}

function trust() {
  return `${header(2)}
    <div class="trust-icon">${icon("shield", 36)}</div>
    <h1>You’re in control</h1>
    <div class="privacy">
      <div class="privacyRow audit">
        <div class="tac">${logo("tac", 106, "TAC Security")}</div>
        <div><b>CASA Tier 3 assessment<span class="certified">${icon("check", 11)}Certified</span></b><p>TAC Security independently tested how Wi protects your Google data.</p></div>
      </div>
      ${row("google", "Sign in securely with Google", "You choose what to share on Google’s screen. Wi never sees your password.")}
      ${row("lock", "Protected by encryption", "Your Google access is kept as an encrypted token, and everything travels over encrypted connections.")}
      ${row("unlink", "Change your mind anytime", "Review or remove access in your Google Account. Delete your Wi account to erase saved data.")}
    </div>
    ${button("learn", "How Wi uses and stores data " + icon("next", 15), "learn")}
    ${button("next", "Review permissions")}`;
}

function details({ gmail, calendar }) {
  const use = [
    gmail && "Wi can read your mail, suggest reminders and send messages you approve.",
    calendar && "Wi can view and edit events across your calendars.",
    "Wi may send relevant content to AI providers to help answer your requests.",
  ]
    .filter(Boolean)
    .join(" ");
  return `${header(0)}<h1>What Wi keeps</h1>
    <div class="privacy">
      ${row("user", "Your Google account", "Wi uses your name, email address and profile picture to identify the one Google account you connect.")}
      ${row("file", "What Wi processes", use)}
      ${row("lock", "What stays with Wi", "Wi keeps a private memory of what it learns from your email and calendar, like people, dates and reminders, so it can answer your questions and remind you. It's used only to help you. An encrypted token lets Wi reach Google without your password.")}
      ${row("unlink", "Stop future access", "Review or revoke access in your Google Account under third-party connections. You can also disconnect in Wi’s Connectors. Choosing fewer apps here won’t revoke earlier permissions.")}
      ${row("trash", "Erase saved information", "Disconnecting stops future access. To erase Wi’s saved information, go to Settings and choose Delete account. Your Google account stays intact.")}
    </div>
    <p class="trademarks">Gmail and Google Calendar are trademarks of Google LLC.</p>
    ${button("done", "Back to privacy")}`;
}

function guide({ gmail, calendar, expert }) {
  // The illustration has no interactive checkboxes. Only Google can grant access.
  const lines = [];
  if (gmail) lines.push(["gmail", "Read your email"], ["gmail", "Send email on your behalf"]);
  if (calendar) lines.push(["calendar", "View and edit calendar events"]);
  const single = lines.length === 1;
  const box = (target = false) =>
    `<span class="box">${icon("check", 16)}${
      target
        ? `
    <span class="wave"></span>
    <svg class="pointer" width="30" height="34" viewBox="0 0 30 34" aria-hidden="true">
      <path d="M3 2.8Q2.1 1.9 2.4 4L7.1 29Q7.7 31 9.2 29L14.5 21.4L19 31Q19.7 32.5 21.2 31.7L23.7 30.5Q25.3 29.7 24.5 28L19.3 18.8L27.7 17.7Q30 17.3 28.1 16Z" fill="#101014" stroke="white" stroke-width="2.1"/>
    </svg>`
        : ""
    }</span>`;
  const label = lines.map(([, text]) => text).join(". ");
  return `${header(3)}
    <div class="demo ${single ? "single" : !calendar ? "duo" : ""}">
      <span class="example-tag" aria-hidden="true">Example</span>
      <div class="paper" role="img" aria-label="Example Google permissions. ${label}.">
        ${single ? '<div class="exampletop">' + logo("calendar", 25) + " Google Calendar</div>" : ""}
        <h2>Select what Wi can access</h2>
        ${single ? "" : '<div class="perm all">' + box(true) + "Select all</div>"}
        ${lines.map(([key, text]) => `<div class="perm">${logo(key, 22)}<span class="label">${text}</span>${box(single)}</div>`).join("")}
      </div>
      <button id="play" class="player" aria-label="Pause animation">${icon("pause", 16)}</button>
    </div>
    <h1>${single ? "Allow Calendar access" : "Remember to select all"}</h1>
    <p class="lead">${
      single
        ? "On Google’s screen, allow Wi to view and edit calendar events so it can " +
          (expert ? "check your availability and add bookings." : "manage your schedule.")
        : "On Google’s screen, choose <b>Select all</b> to use every feature you picked. You can also grant individual permissions."
    }</p>
    ${button("next", "Continue to Google")}`;
}

function authorize(mode, url, { gmail, calendar }) {
  const sources = [gmail && "gmail", calendar && "calendar"].filter(Boolean).join(",");
  if (mode === "whatsapp") {
    const form = document.getElementById("link-form");
    form.elements.sources.value = sources;
    form.requestSubmit();
    return;
  }
  if (mode === "booking") {
    window.location.assign("/api/me/expert/calendar/google/connect?sources=calendar");
    return;
  }
  const signup = mode === "expert" || mode === "calendar";
  const target = new URL(signup ? "/auth/expert-google" : "/connect/google/start", location.origin);
  if (signup) {
    for (const key of ["tz", "terms", "mock_email"]) {
      if (url.searchParams.has(key)) target.searchParams.set(key, url.searchParams.get(key));
    }
  }
  target.searchParams.set("sources", sources);
  window.location.assign(target);
}

let active = false;

function openReview(mode, url, standalone) {
  if (active) return;
  active = true;
  const expert = ["expert", "calendar", "booking"].includes(mode);
  const calendarOnly = mode === "booking" || mode === "calendar";
  const preset = mode === "user" ? url.searchParams.get("sources") : null;
  const selection = {
    expert,
    calendarOnly,
    gmail: !calendarOnly && preset !== "calendar",
    calendar: preset !== "gmail",
  };
  const host = document.createElement("div");
  const shadow = host.attachShadow({ mode: "open" });
  const style = document.createElement("link");
  style.rel = "stylesheet";
  style.href = "/static/google-connect/dialog.css";
  const dialog = document.createElement("dialog");
  dialog.setAttribute("aria-labelledby", "review-title");
  const find = (selector) => dialog.querySelector(selector);
  const previous = { trust: "choose", details: "trust", guide: "trust" };
  const views = { choose, trust, details, guide };
  let step = "choose";

  function updateChoices() {
    const none = !selection.gmail && !selection.calendar;
    find("#next").disabled = none;
    find("#hint").innerHTML = none
      ? "Choose at least one app to continue."
      : icon("lock", 14) + "You’ll review permissions before connecting.";
  }

  function show(next) {
    step = next;
    dialog.dataset.page = step;
    dialog.innerHTML = `<div class="sheet ${step}">${views[step](selection)}</div>`;
    if (step === "choose") updateChoices();
    const title = find("h1");
    title.id = "review-title";
    title.tabIndex = -1;
    title.focus({ preventScroll: true });
    dialog.scrollTop = 0;
  }

  const close = () => {
    if (!active) return;
    active = false;
    host.remove();
    window.removeEventListener("pageshow", restore);
    if (standalone) {
      if (mode === "whatsapp") {
        document.getElementById("link-form").elements.token.value = "";
        document.querySelector("main p").textContent =
          "Google wasn’t connected. You can reopen the link in WhatsApp.";
      } else {
        const back = mode === "booking" ? "/experts/calendar" : expert ? "/expert" : "/";
        window.location.replace(back);
      }
    }
  };
  // Back from the account picker can restore a page from the browser cache.
  function restore(event) {
    if (!event.persisted) return;
    if (mode === "whatsapp") dialog.close();
    else if (step === "guide") show("guide");
  }
  dialog.addEventListener("close", close);
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) {
      dialog.close();
      return;
    }
    const control = event.target.closest("button");
    if (!control || control.disabled) return;
    switch (control.id) {
      case "close":
        dialog.close();
        break;
      case "back":
      case "done":
        show(previous[step]);
        break;
      case "learn":
        show("details");
        break;
      case "gmail":
      case "calendar":
        selection[control.id] = !selection[control.id];
        control.setAttribute("aria-checked", selection[control.id]);
        updateChoices();
        break;
      case "play": {
        const paused = find(".demo").classList.toggle("paused");
        control.setAttribute("aria-label", paused ? "Play animation" : "Pause animation");
        control.innerHTML = icon(paused ? "play" : "pause", 16);
        break;
      }
      case "next":
        if (step === "choose") show("trust");
        else if (step === "trust") show("guide");
        else {
          control.disabled = true;
          control.textContent = "Connecting…";
          authorize(mode, url, selection);
        }
        break;
    }
  });
  style.onload = () => {
    window.addEventListener("pageshow", restore);
    dialog.showModal();
    show("choose");
  };
  style.onerror = () => {
    host.remove();
    active = false;
    if (!standalone) window.location.assign(url);
    else
      document.querySelector("main p").textContent =
        "We couldn’t load the permissions guide. Please reopen your link.";
  };
  shadow.append(style, dialog);
  document.body.append(host);
}

const standaloneMode = document.body.dataset.googleReview;
if (standaloneMode) {
  if (standaloneMode === "whatsapp" && !document.getElementById("link-form").elements.token.value) {
    document.querySelector("main p").textContent =
      "This link is incomplete. Message Wi on WhatsApp for a new one.";
  } else {
    openReview(standaloneMode, new URL(location.href), true);
  }
} else {
  // Plain links still open the same review in a new tab or before hydration.
  document.addEventListener("click", (event) => {
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey
    )
      return;
    const link = event.target.closest("a[href]");
    if (!link || link.target || link.hasAttribute("download")) return;
    const url = new URL(link.href);
    if (url.origin !== location.origin) return;
    const mode = routes.get(url.pathname);
    if (!mode) return;
    event.preventDefault();
    openReview(mode, url, false);
  });
}
