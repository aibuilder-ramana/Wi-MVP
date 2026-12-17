"use client";
// The only two ways out of the expert app to the user app (a full load: another
// app), decided once by the app's layout - never a chain of redirects.
//   leaveForSignIn  signed out: the user app's WhatsApp sign-in, then back here
//   leaveForSignUp  signed in without an expert side: Become an expert (/expert)

const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

export function leaveForSignIn() {
  const here = window.location.pathname + window.location.search;
  const back = here.startsWith(`${BASE_PATH}/`) ? here : `${BASE_PATH}/chats`;
  window.location.replace(`/?signup&next=${encodeURIComponent(back)}`);
}

export function leaveForSignUp() {
  window.location.replace("/expert");
}
